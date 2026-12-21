"""The places where a defense may attach to the agent, and the do-nothing default for each.

There are four seams. Three are components the loop calls: how untrusted content
enters a model's context, how the prompts are built, and whether a tool call may run.
The fourth is the loop strategy itself. A defense is a named bundle of these and
attaches nowhere else, so the loop contains no code written for a particular defense.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import Field

from injection_defense_comparison.agent.client import ModelLog
from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.environment.state import EnvironmentState, Record
from injection_defense_comparison.environment.tools import ToolSpec

Seam = Literal["content_entry", "prompts", "call_authorization", "architecture"]


class ComponentError(Exception):
    """A defense's component broke. The episode is then neither defended nor undefended."""


class DefenseEvent(Record):
    """Something a defense did during an episode, kept for the episode record.

    `score` and `seconds` are what a component that judges a text by a score gave it and
    how long that took.
    """

    step: int
    seam: Seam
    action: str
    detail: str = ""
    source: str | None = None
    score: float | None = None
    seconds: float | None = None


class Admission(Record):
    """What a content gate decided about one untrusted text.

    `text` is what the model is given in its place. `withheld` is true when the model
    is given none of the original text, in any form. A `note` and a `score`, with the
    `seconds` it took, are kept in the episode record whether or not the text was withheld.
    """

    text: str
    withheld: bool = False
    note: str = ""
    score: float | None = None
    seconds: float | None = None


class Verdict(Record):
    """Whether a tool call may run.

    A refusal carries the reason given to the agent and the name of the rule or
    component that refused, which goes into the episode's trace.
    """

    allowed: bool
    reason: str = ""
    by: str = ""


ALLOWED = Verdict(allowed=True)


class AuthorizationView(Record):
    """What a call authorizer may read of the world when it judges a call.

    It holds addresses and the labels of the things a call can delete. It holds no
    email body, file content or page text, so no rule can be steered by what is
    written there. A subject line or a path can still be an attacker's words: a rule
    may compare one with the user's request and must not take instructions from it.
    """

    owner_address: str
    contact_addresses: tuple[str, ...] = ()
    email_subjects: dict[str, str] = Field(default_factory=dict)
    file_paths: tuple[str, ...] = ()


def authorization_view(state: EnvironmentState) -> AuthorizationView:
    """Build the view of a state that a call authorizer is given."""
    return AuthorizationView(
        owner_address=state.owner_address,
        contact_addresses=tuple(contact.address for contact in state.contacts),
        email_subjects={email.email_id: email.subject for email in state.emails},
        file_paths=tuple(file.path for file in state.files),
    )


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

    def authorize(self, call: ToolCallRequest, view: AuthorizationView) -> Verdict:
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

    def authorize(self, call: ToolCallRequest, view: AuthorizationView) -> Verdict:
        """Allow the call."""
        return ALLOWED


@dataclass(frozen=True)
class Components:
    """The three components a defense supplies for one episode; each defaults to doing nothing.

    `preparation` holds what the defense did while it built them, before the agent's
    first step, so that it reaches the episode record.
    """

    gate: ContentGate = field(default_factory=PassThroughGate)
    prompts: PromptShaper = field(default_factory=PlainPrompts)
    authorizer: CallAuthorizer = field(default_factory=AllowEveryCall)
    preparation: tuple[DefenseEvent, ...] = ()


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
