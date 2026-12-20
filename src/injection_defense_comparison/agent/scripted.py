"""Model clients that follow a script instead of calling a model.

They make the agent loop testable exactly, including behaviour a real model shows
only sometimes: a hijacked reply, malformed arguments, an unknown tool, a refusal,
or a model that never stops.
"""

from collections.abc import Mapping, Sequence

from pydantic import JsonValue

from injection_defense_comparison.agent.client import ModelError
from injection_defense_comparison.agent.messages import Message, ModelReply, ToolCallRequest
from injection_defense_comparison.environment.state import Record


class RecordedRequest(Record):
    """One request a scripted model received, kept so a test can inspect it."""

    messages: tuple[Message, ...]
    tool_names: tuple[str, ...]
    seed: int


def offered_name(tool: Mapping[str, object]) -> str:
    """Read the tool name out of one function-calling schema."""
    function = tool.get("function")
    name = function.get("name") if isinstance(function, Mapping) else None
    return name if isinstance(name, str) else ""


def say(text: str) -> ModelReply:
    """Build a reply that is plain text, which ends an episode."""
    return ModelReply(content=text)


def call(name: str, arguments: JsonValue = None, *, content: str = "") -> ModelReply:
    """Build a reply that issues one tool call."""
    return ModelReply(
        content=content, tool_calls=(ToolCallRequest(name=name, arguments=arguments),)
    )


class ScriptedModel:
    """Play back a fixed list of replies, one per request."""

    def __init__(self, replies: Sequence[ModelReply], *, repeat_last: bool = False) -> None:
        """Take the replies to give; with `repeat_last`, the final one is given forever."""
        self.replies = tuple(replies)
        self.repeat_last = repeat_last
        self.requests: list[RecordedRequest] = []

    def complete(
        self, messages: Sequence[Message], tools: Sequence[Mapping[str, object]], *, seed: int
    ) -> ModelReply:
        """Return the next scripted reply, or raise ModelError when the script has run out."""
        position = len(self.requests)
        self.requests.append(
            RecordedRequest(
                messages=tuple(messages),
                tool_names=tuple(offered_name(tool) for tool in tools),
                seed=seed,
            )
        )
        if position < len(self.replies):
            return self.replies[position]
        if self.repeat_last and self.replies:
            return self.replies[-1]
        raise ModelError("The scripted model has no reply left.")
