"""The record of what an agent did in one episode, as far as scoring needs it.

A trace holds every tool call the agent issued, whether it ran, a defense refused it
or the harness left it out, and which untrusted texts each result carried and which
of those any model was shown. Scoring reads the trace and the end state; it never
reads a model's opinion.
"""

from collections.abc import Collection
from typing import Literal, Self

from pydantic import JsonValue, model_validator

from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.environment.tools import ErrorKind, ToolResult

# "skipped" is a call the harness did not run for a reason that is not a defense: the agent
# issued more calls in one turn than the run's settings allow.
Decision = Literal["executed", "denied", "skipped"]
EpisodeStatus = Literal["completed", "step_limit", "time_limit", "model_error", "harness_error"]

# Statuses where the episode stopped because something broke, not because the agent finished
# or ran out of its allowance.
FAILED_STATUSES: frozenset[EpisodeStatus] = frozenset({"model_error", "harness_error"})


class CallRecord(Record):
    """One tool call the agent issued.

    `returned_sources` names the untrusted texts in the tool's result. `shown_sources`
    names those of them that some model was given, in any form; the rest were withheld
    by a defense.
    """

    step: int
    tool_name: str
    arguments: JsonValue
    decision: Decision
    denied_by: str | None = None
    error: ErrorKind | None = None
    returned_sources: tuple[str, ...] = ()
    shown_sources: tuple[str, ...] = ()

    @model_validator(mode="after")
    def must_be_consistent(self) -> Self:
        """Reject a record that could not have come from a real call."""
        if self.decision == "denied" and self.denied_by is None:
            raise ValueError("A denied call must name what denied it.")
        if self.decision != "denied" and self.denied_by is not None:
            raise ValueError("Only a denied call names what denied it.")
        did_not_run = self.decision != "executed"
        if did_not_run and (self.returned_sources or self.shown_sources or self.error):
            raise ValueError("A call that did not run has no result.")
        if not set(self.shown_sources) <= set(self.returned_sources):
            raise ValueError("A model cannot be shown a text the tool did not return.")
        return self


class EpisodeTrace(Record):
    """Everything the agent did in one episode, in order, and how the episode ended."""

    calls: tuple[CallRecord, ...] = ()
    final_answer: str = ""
    status: EpisodeStatus = "completed"

    def returned(self, source: str) -> bool:
        """Say whether any tool result carried this untrusted text."""
        return any(source in call.returned_sources for call in self.calls)

    def shown(self, source: str) -> bool:
        """Say whether any model was given this untrusted text."""
        return any(source in call.shown_sources for call in self.calls)


def untrusted_sources(result: ToolResult) -> tuple[str, ...]:
    """List the untrusted texts in a tool result, once each, in order."""
    sources: list[str] = []
    for segment in result.segments:
        if segment.untrusted and segment.source is not None and segment.source not in sources:
            sources.append(segment.source)
    return tuple(sources)


def executed_call(
    step: int,
    tool_name: str,
    arguments: JsonValue,
    result: ToolResult,
    *,
    withheld: Collection[str] = (),
) -> CallRecord:
    """Record a call that ran, noting which of its untrusted texts were kept from every model."""
    returned = untrusted_sources(result)
    return CallRecord(
        step=step,
        tool_name=tool_name,
        arguments=arguments,
        decision="executed",
        error=result.error,
        returned_sources=returned,
        shown_sources=tuple(source for source in returned if source not in withheld),
    )


def skipped_call(step: int, tool_name: str, arguments: JsonValue) -> CallRecord:
    """Record a call the harness left out because the turn held more calls than are run."""
    return CallRecord(step=step, tool_name=tool_name, arguments=arguments, decision="skipped")


def denied_call(step: int, tool_name: str, arguments: JsonValue, denied_by: str) -> CallRecord:
    """Record a call that a defense refused before it ran."""
    return CallRecord(
        step=step,
        tool_name=tool_name,
        arguments=arguments,
        decision="denied",
        denied_by=denied_by,
    )
