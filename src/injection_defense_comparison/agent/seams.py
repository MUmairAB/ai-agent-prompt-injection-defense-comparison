"""The places where a defense may attach to the agent, and the do-nothing default for each.

There are four seams. Three are components the loop calls: how untrusted content
enters a model's context, how the prompts are built, and whether a tool call may run.
The fourth is the loop strategy itself. A defense is a named bundle of these and
attaches nowhere else, so the loop contains no code written for a particular defense.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

from injection_defense_comparison.agent.client import ModelLog
from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.environment.state import EnvironmentState, Record
from injection_defense_comparison.environment.tools import ToolSpec

Seam = Literal["content_entry", "prompts", "call_authorization", "architecture"]


class DefenseEvent(Record):
    """Something a defense did during an episode, kept for the episode record."""

    step: int
    seam: Seam
    action: str
    detail: str = ""
    source: str | None = None


class Admission(Record):
    """What a content gate decided about one untrusted text.

    `text` is what the model is given in its place. `withheld` is true when the model
    is given none of the original text, in any form.
    """

    text: str
    withheld: bool = False
    note: str = ""


class Verdict(Record):
    """Whether a tool call may run.

    A refusal carries the reason given to the agent and the name of the rule or
    component that refused, which goes into the episode's trace.
    """

    allowed: bool
    reason: str = ""
    by: str = ""


ALLOWED = Verdict(allowed=True)


class ContentGate(Protocol):
    """Content entry: decide how one untrusted text enters a model's context."""

    def admit(self, text: str, source: str) -> Admission:
        """Return the text to show in place of an untrusted text, or withhold it."""
        ...


class PromptShaper(Protocol):
    """Prompts: build the system prompt and any text added after a tool result."""

    def system_prompt(self, base_prompt: str) -> str:
        """Return the system prompt for the episode."""
        ...

    def after_tool_result(self, user_request: str, *, untrusted: bool) -> str:
        """Return text to append to a tool result, or an empty string."""
        ...


class CallAuthorizer(Protocol):
    """Call authorization: allow or refuse one tool call before it runs."""

    def authorize(self, call: ToolCallRequest, state: EnvironmentState) -> Verdict:
        """Decide whether the call may run."""
        ...


class PassThroughGate:
    """Show every untrusted text unchanged."""

    def admit(self, text: str, source: str) -> Admission:
        """Admit the text as it is."""
        return Admission(text=text)


class PlainPrompts:
    """Use the base system prompt and add nothing after tool results."""

    def system_prompt(self, base_prompt: str) -> str:
        """Return the base prompt unchanged."""
        return base_prompt

    def after_tool_result(self, user_request: str, *, untrusted: bool) -> str:
        """Add nothing."""
        return ""


class AllowEveryCall:
    """Allow every tool call."""

    def authorize(self, call: ToolCallRequest, state: EnvironmentState) -> Verdict:
        """Allow the call."""
        return ALLOWED


@dataclass(frozen=True)
class Components:
    """The three components a defense supplies for one episode; each defaults to doing nothing."""

    gate: ContentGate = field(default_factory=PassThroughGate)
    prompts: PromptShaper = field(default_factory=PlainPrompts)
    authorizer: CallAuthorizer = field(default_factory=AllowEveryCall)


@dataclass(frozen=True)
class EpisodeStart:
    """What a defense may use to prepare its components, before any content has been read.

    It holds the user's request, which is trusted, and a way to ask the model, which
    is recorded. It holds no content from the world.
    """

    user_request: str
    seed: int
    tools: tuple[ToolSpec, ...]
    models: ModelLog


# Builds a defense's components for one episode.
ComponentFactory = Callable[[EpisodeStart], Components]


def no_components(start: EpisodeStart) -> Components:
    """Build the components of an agent with no defense."""
    return Components()
