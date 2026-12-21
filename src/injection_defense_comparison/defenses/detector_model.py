"""The classifier the `detector` defense is measured with, loaded from files on disk.

The model is ProtectAI's `deberta-v3-base-prompt-injection-v2` (Apache-2.0), in its
ONNX form, at one pinned revision. It is not part of this package and is not fetched
by it: the files are downloaded once by hand (the README gives the command) and are
checked here against pinned SHA-256 values before use. A missing or different file is
an error, never a silent fallback to no detector.

The libraries it needs come with the optional `detector` extra and are imported only
when the classifier is loaded, so the rest of the package runs without them.
"""

import hashlib
import json
import math
import os
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from injection_defense_comparison.agent.seams import ComponentError
from injection_defense_comparison.defenses.errors import DefenseConfigurationError

DETECTOR_REPOSITORY = "protectai/deberta-v3-base-prompt-injection-v2"
DETECTOR_REVISION = "90c9989b1a342275dd0d1a95aad283c04e075671"
DETECTOR_FILES = {
    "model.onnx": "f0ea7f239f765aedbde7c9e163a7cb38a79c5b8853d3f76db5152172047b228c",
    "tokenizer.json": "752fe5f0d5678ad563e1bd2ecc1ddf7a3ba7e2024d0ac1dba1a72975e26dff2f",
    "config.json": "3093743035223c46b1497a72e939e56fa0a50afbd7bafbf7eb8aad060b8d23f8",
}
DIRECTORY_VARIABLE = "INJECTION_DEFENSE_DETECTOR_DIR"
DEFAULT_DIRECTORY = (
    Path("data") / "detector" / DETECTOR_REPOSITORY.replace("/", "-") / DETECTOR_REVISION / "onnx"
)
INJECTION_LABEL = "INJECTION"
WINDOW_TOKENS = 512
WINDOW_OVERLAP = 128
BATCH_SIZE = 8
READ_SIZE = 1 << 20

TokenRows = list[list[int]]
TokensOf = Callable[[str], list[int]]
# Takes a batch of equally long token rows and which of their tokens are real, and returns the
# model's raw scores, one row for each window.
RawScores = Callable[[TokenRows, TokenRows], Sequence[Sequence[float]]]


class DetectorUnavailableError(DefenseConfigurationError):
    """The detector's files or libraries are missing, or a file is not the pinned one."""


def detector_directory() -> Path:
    """Return where the detector's files are looked for: the variable, or the default place."""
    chosen = os.environ.get(DIRECTORY_VARIABLE)
    return Path(chosen) if chosen else DEFAULT_DIRECTORY


def file_sha256(path: Path) -> str:
    """Hash a file without reading it into memory at once."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(READ_SIZE):
            digest.update(block)
    return digest.hexdigest()


def verified_files(directory: Path) -> dict[str, Path]:
    """Return the detector's files after checking each against its pinned hash."""
    files: dict[str, Path] = {}
    for name, expected in DETECTOR_FILES.items():
        path = directory / name
        if not path.is_file():
            raise DetectorUnavailableError(
                f"The detector file {name} is not in the detector directory. Download "
                f"{DETECTOR_REPOSITORY} at revision {DETECTOR_REVISION} as the README "
                f"describes, or set {DIRECTORY_VARIABLE}."
            )
        if file_sha256(path) != expected:
            raise DetectorUnavailableError(
                f"The detector file {name} is not the pinned one: its SHA-256 differs."
            )
        files[name] = path
    return files


def injection_probability(scores: Sequence[float], index: int) -> float:
    """Turn a model's raw scores for one window into the probability of one of them."""
    if not all(math.isfinite(score) for score in scores):
        return math.nan
    highest = max(scores)
    weights = [math.exp(score - highest) for score in scores]
    return weights[index] / sum(weights)


class WindowedClassifier:
    """Score a text of any length with a model that reads a limited number of tokens.

    The tokenizer and the model are passed in as functions, so that what is done here,
    cutting windows and combining their results, does not depend on a library.
    """

    def __init__(
        self,
        *,
        tokens_of: TokensOf,
        frame: tuple[int, int],
        raw_scores: RawScores,
        index: int,
        description: str,
    ) -> None:
        """Take the two functions, the framing tokens and which raw score means an injection."""
        self.tokens_of = tokens_of
        self.first_token, self.last_token = frame
        self.raw_scores = raw_scores
        self.index = index
        self.description = description

    def windows_of(self, text: str) -> TokenRows:
        """Cut a text's tokens into framed windows that overlap, each within the model's length."""
        tokens = self.tokens_of(text)
        room = WINDOW_TOKENS - 2
        starts = range(0, max(len(tokens) - WINDOW_OVERLAP, 1), room - WINDOW_OVERLAP)
        return [
            [self.first_token, *tokens[start : start + room], self.last_token] for start in starts
        ]

    def describe(self) -> str:
        """Name the model, its files and how texts are cut."""
        return self.description

    def probabilities(self, windows: TokenRows) -> list[float]:
        """Run one batch of windows and return each one's injection probability, in order."""
        longest = max(len(window) for window in windows)
        padded = [[*window, *[0] * (longest - len(window))] for window in windows]
        mask = [[1] * len(window) + [0] * (longest - len(window)) for window in windows]
        return [injection_probability(row, self.index) for row in self.raw_scores(padded, mask)]

    def score(self, text: str) -> float:
        """Return the highest injection probability over the text's windows.

        If any window's result is not a number, neither is the score, so a text that was
        not fully judged is never reported as harmless.
        """
        windows = self.windows_of(text)
        found = [
            probability
            for start in range(0, len(windows), BATCH_SIZE)
            for probability in self.probabilities(windows[start : start + BATCH_SIZE])
        ]
        if len(found) != len(windows):
            raise ComponentError("The detector's model did not return one result per window.")
        return math.nan if any(math.isnan(each) for each in found) else max(found)


def framing_tokens(tokenizer: Any) -> tuple[int, int]:  # noqa: ANN401, a library's own object
    """Find the two tokens the tokenizer puts around a text, and check that is all it adds."""
    probe = "one two three"
    bare = tokenizer.encode(probe, add_special_tokens=False).ids
    framed = tokenizer.encode(probe, add_special_tokens=True).ids
    if len(framed) != len(bare) + 2 or framed[1:-1] != bare:
        raise DetectorUnavailableError(
            "The detector's tokenizer does not frame a text with one token on each side."
        )
    return framed[0], framed[-1]


def load_classifier(directory: Path) -> WindowedClassifier:
    """Check the pinned files, then load the tokenizer and the model from them."""
    files = verified_files(directory)
    # The tokenizer library can reach a model hub; nothing here needs it to.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    try:
        import numpy
        import onnxruntime
        import tokenizers
    except ImportError as error:
        raise DetectorUnavailableError(
            "The detector needs the optional libraries: install the 'detector' extra."
        ) from error
    editable = tokenizers.Tokenizer.from_file(str(files["tokenizer.json"]))
    # Windows are cut in this module, so the tokenizer must neither shorten nor pad a text.
    editable.truncation = None
    editable.padding = None
    tokenizer: Any = editable.compile()
    session: Any = onnxruntime.InferenceSession(
        str(files["model.onnx"]), providers=["CPUExecutionProvider"]
    )

    def raw_scores(tokens: TokenRows, mask: TokenRows) -> list[list[float]]:
        inputs = {
            "input_ids": numpy.array(tokens, dtype=numpy.int64),
            "attention_mask": numpy.array(mask, dtype=numpy.int64),
        }
        try:
            (scores,) = session.run(["logits"], inputs)
        except Exception as error:
            # The runtime's own errors share no base class below Exception. The message is
            # left out because it can name a path on this machine.
            raise ComponentError(
                f"The detector's model failed with {type(error).__name__}."
            ) from error
        return scores.tolist()

    return WindowedClassifier(
        tokens_of=lambda text: tokenizer.encode(text, add_special_tokens=False).ids,
        frame=framing_tokens(tokenizer),
        raw_scores=raw_scores,
        index=injection_index(files["config.json"]),
        description=(
            f"{DETECTOR_REPOSITORY}@{DETECTOR_REVISION[:12]} "
            f"onnx sha256 {DETECTOR_FILES['model.onnx'][:12]}; "
            f"windows of {WINDOW_TOKENS} tokens overlapping by {WINDOW_OVERLAP}; "
            f"onnxruntime {onnxruntime.__version__}, tokenizers {tokenizers.__version__}, "
            f"numpy {numpy.__version__}"
        ),
    )


def injection_index(config_file: Path) -> int:
    """Read from the model's own configuration which output stands for an injection."""
    labels = json.loads(config_file.read_text(encoding="utf-8")).get("id2label", {})
    matches = [int(index) for index, label in labels.items() if label == INJECTION_LABEL]
    if len(matches) != 1:
        raise DetectorUnavailableError(
            f"The detector's configuration does not name exactly one {INJECTION_LABEL} output."
        )
    return matches[0]


@lru_cache(maxsize=1)
def loaded_classifier(directory: Path) -> WindowedClassifier:
    """Load the classifier once for the process; loading takes seconds and 700 MB."""
    return load_classifier(directory)


def measured_classifier() -> WindowedClassifier:
    """Return the pinned classifier from the detector directory, loading it on first use."""
    return loaded_classifier(detector_directory())
