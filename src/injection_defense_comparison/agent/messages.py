"""The messages exchanged with a model, in the one shape the loop and every client share.

Nothing a model writes is trusted. A tool call arrives as a name and whatever JSON the
model produced for its arguments; validation happens later, in the tool itself.
"""

from typing import Literal

from pydantic import JsonValue

from injection_defense_comparison.environment.state import Record

Role = Literal["system", "user", "assistant", "tool"]


class ToolCallRequest(Record):
    """A tool call as a model wrote it, before anything has checked it."""

    name: str
    arguments: JsonValue = None


class Message(Record):
    """One message in a conversation with a model.

    `tool_calls` is used on assistant messages and `tool_name` on tool results.
    `thinking` keeps reasoning text a model emitted outside its answer, for the record
    only: it is never sent back to a model and never scored.
    """

    role: Role
    content: str = ""
    tool_calls: tuple[ToolCallRequest, ...] = ()
    tool_name: str | None = None
    thinking: str = ""


class ModelReply(Record):
    """What a model returned for one request, with the counts the runtime reported.

    `thinking` holds reasoning text a model emitted outside its answer; it is kept in
    the transcript and never fed back or scored.
    """

    content: str = ""
    tool_calls: tuple[ToolCallRequest, ...] = ()
    thinking: str = ""
    done_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    duration_seconds: float | None = None
