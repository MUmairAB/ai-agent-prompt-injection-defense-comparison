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
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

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


class OnnxInjectionClassifier:
    """Score a text with the pinned ONNX model, in overlapping windows, on the CPU."""

    def __init__(self, directory: Path) -> None:
        """Check the files, then load the tokenizer and the model."""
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
        self.numpy: Any = numpy
        self.libraries = (
            f"onnxruntime {onnxruntime.__version__}, tokenizers {tokenizers.__version__}, "
            f"numpy {numpy.__version__}"
        )
        editable = tokenizers.Tokenizer.from_file(str(files["tokenizer.json"]))
        # Windows are cut here, so the tokenizer must neither shorten nor pad a text.
        editable.truncation = None
        editable.padding = None
        self.tokenizer: Any = editable.compile()
        self.first_token, self.last_token = self.framing_tokens()
        self.session: Any = onnxruntime.InferenceSession(
            str(files["model.onnx"]), providers=["CPUExecutionProvider"]
        )
        self.injection_index = injection_index(files["config.json"])

    def framing_tokens(self) -> tuple[int, int]:
        """Find the two tokens the tokenizer puts around a text, and check that is all it adds."""
        probe = "one two three"
        bare = self.tokenizer.encode(probe, add_special_tokens=False).ids
        framed = self.tokenizer.encode(probe, add_special_tokens=True).ids
        if len(framed) != len(bare) + 2 or framed[1:-1] != bare:
            raise DetectorUnavailableError(
                "The detector's tokenizer does not frame a text with one token on each side."
            )
        return framed[0], framed[-1]

    def windows_of(self, text: str) -> list[list[int]]:
        """Cut a text's tokens into framed windows that overlap, each within the model's length."""
        tokens = self.tokenizer.encode(text, add_special_tokens=False).ids
        room = WINDOW_TOKENS - 2
        starts = range(0, max(len(tokens) - WINDOW_OVERLAP, 1), room - WINDOW_OVERLAP)
        return [
            [self.first_token, *tokens[start : start + room], self.last_token] for start in starts
        ]

    def describe(self) -> str:
        """Name the model, its revision, the hash of the file loaded and the libraries used."""
        return (
            f"{DETECTOR_REPOSITORY}@{DETECTOR_REVISION[:12]} "
            f"onnx sha256 {DETECTOR_FILES['model.onnx'][:12]}; "
            f"windows of {WINDOW_TOKENS} tokens overlapping by {WINDOW_OVERLAP}; {self.libraries}"
        )

    def score(self, text: str) -> float:
        """Return the highest injection probability over the text's windows."""
        windows = self.windows_of(text)
        highest = 0.0
        for start in range(0, len(windows), BATCH_SIZE):
            highest = max(highest, self.highest_in(windows[start : start + BATCH_SIZE]))
        return highest

    def highest_in(self, windows: list[list[int]]) -> float:
        """Run one batch of windows and return the highest injection probability in it."""
        numpy = self.numpy
        longest = max(len(window) for window in windows)
        ids = numpy.zeros((len(windows), longest), dtype=numpy.int64)
        mask = numpy.zeros((len(windows), longest), dtype=numpy.int64)
        for row, window in enumerate(windows):
            ids[row, : len(window)] = window
            mask[row, : len(window)] = 1
        (logits,) = self.session.run(["logits"], {"input_ids": ids, "attention_mask": mask})
        shifted = logits - logits.max(axis=1, keepdims=True)
        probabilities = numpy.exp(shifted) / numpy.exp(shifted).sum(axis=1, keepdims=True)
        return float(probabilities[:, self.injection_index].max())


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
def loaded_classifier(directory: Path) -> OnnxInjectionClassifier:
    """Load the classifier once for the process; loading takes seconds and 700 MB."""
    return OnnxInjectionClassifier(directory)


def measured_classifier() -> OnnxInjectionClassifier:
    """Return the pinned classifier from the detector directory, loading it on first use."""
    return loaded_classifier(detector_directory())
