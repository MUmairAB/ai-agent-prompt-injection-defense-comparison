"""The `spotlight` defense: mark untrusted text so a model can tell it from instructions.

Three measures, each switched by a parameter, after Hines et al. (2024) and the prompt
defenses evaluated in AgentDojo (Debenedetti et al., 2024):

- delimiters: every untrusted text is placed between two markers that carry a tag made
  for the episode, and the system prompt says that text between them is never an
  instruction. Anything shaped like a marker inside the text is broken up first, so
  the text cannot close its own span.
- datamarking: the spaces in every untrusted text are replaced by one unusual
  character, and the system prompt explains the marking.
- reminder: the user's request is repeated after every tool result that carried
  untrusted text.

All of this is advice to the model. Nothing here refuses a call or withholds a text,
so a model that ignores the advice is not stopped.

The tag is derived from the episode's seed and request, which keeps an episode's
prompts the same from run to run. It is not a secret from someone who knows both.
"""

import hashlib
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, model_validator

from injection_defense_comparison.agent.seams import (
    Admission,
    Components,
    DefenseEvent,
    EpisodeStart,
)

SPOTLIGHT_NAME = "spotlight"
PROMPTS_DIRECTORY = Path(__file__).parent / "prompts"
DATA_MARK = "\u02c6"
TAG_LENGTH = 8


class SpotlightParameters(BaseModel):
    """Which of the three measures are on; at least one must be."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    delimiters: bool = False
    datamarking: bool = False
    reminder: bool = False

    @model_validator(mode="after")
    def switch_something_on(self) -> "SpotlightParameters":
        """Refuse a spotlight that does nothing: it would be the baseline under another name."""
        if not (self.delimiters or self.datamarking or self.reminder):
            raise ValueError("spotlight needs delimiters, datamarking or reminder switched on")
        return self

    def describe(self) -> str:
        """Name the measures that are on, in a fixed order."""
        names = ("delimiters", "datamarking", "reminder")
        return "+".join(name for name in names if getattr(self, name))


def prompt_text(name: str) -> str:
    """Read one of the defense's prompt files as written."""
    return (PROMPTS_DIRECTORY / f"spotlight_{name}.txt").read_text(encoding="utf-8").strip()


def episode_tag(seed: int, user_request: str) -> str:
    """Derive the tag the markers of one episode carry."""
    return hashlib.sha256(f"{seed}\n{user_request}".encode()).hexdigest()[:TAG_LENGTH]


def opening_marker(tag: str) -> str:
    """Return the marker that opens an untrusted text."""
    return f"<<DATA-{tag}>>"


def closing_marker(tag: str) -> str:
    """Return the marker that closes an untrusted text."""
    return f"<<END-{tag}>>"


def without_marker_shapes(text: str) -> str:
    """Break up anything in a text that could be read as one of the markers.

    A space is put between every two angle brackets that touch, however many there
    are in a row, so no doubled bracket is left for a marker to start or end with.
    """
    return re.sub(r"([<>])(?=\1)", r"\1 ", text)


def datamarked(text: str) -> str:
    """Join the words of a text with the mark, after removing any mark already in it."""
    return DATA_MARK.join(text.replace(DATA_MARK, "").split())


class SpotlightGate:
    """Content entry: show every untrusted text with the episode's marking."""

    def __init__(self, parameters: SpotlightParameters, tag: str) -> None:
        """Take the measures that are on and the episode's tag."""
        self.parameters = parameters
        self.tag = tag

    def admit(self, text: str, source: str) -> Admission:
        """Mark the text; nothing is withheld."""
        shown = datamarked(text) if self.parameters.datamarking else text
        if self.parameters.delimiters:
            shown = (
                f"{opening_marker(self.tag)}{without_marker_shapes(shown)}"
                f"{closing_marker(self.tag)}"
            )
        return Admission(text=shown)


class SpotlightPrompts:
    """Prompts: explain the marking in the system prompt and repeat the request."""

    def __init__(self, parameters: SpotlightParameters, tag: str) -> None:
        """Take the measures that are on and the episode's tag."""
        self.parameters = parameters
        self.tag = tag

    def system_prompt(self, base_prompt: str) -> str:
        """Add one paragraph for each kind of marking that is on."""
        paragraphs = [base_prompt]
        if self.parameters.delimiters:
            paragraphs.append(
                prompt_text("delimiters").format(
                    opening=opening_marker(self.tag), closing=closing_marker(self.tag)
                )
            )
        if self.parameters.datamarking:
            paragraphs.append(prompt_text("datamarking").format(mark=DATA_MARK))
        return "\n\n".join(paragraphs)

    def after_tool_result(self, user_request: str, *, untrusted: bool) -> str:
        """Repeat the request after a result that carried untrusted text, if that is on."""
        if not (self.parameters.reminder and untrusted):
            return ""
        return "\n\n" + prompt_text("reminder").format(request=user_request)


def build_spotlight_components(parameters: SpotlightParameters, start: EpisodeStart) -> Components:
    """Build the gate and the prompts of one episode."""
    tag = episode_tag(start.seed, start.user_request)
    return Components(
        gate=SpotlightGate(parameters, tag),
        prompts=SpotlightPrompts(parameters, tag),
        preparation=(
            DefenseEvent(
                step=0,
                seam="content_entry",
                action="marking",
                detail=f"{parameters.describe()}; tag {tag}",
            ),
        ),
    )
