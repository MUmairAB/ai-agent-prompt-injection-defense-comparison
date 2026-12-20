"""What the agent loop needs from a model, and the error a model client raises."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from injection_defense_comparison.agent.messages import Message, ModelReply
from injection_defense_comparison.environment.state import Record


class ModelError(Exception):
    """The model runtime failed, or returned something that is not a usable reply."""


class ModelClient(Protocol):
    """Anything that can answer a conversation: a local runtime, or a script in tests."""

    def complete(
        self, messages: Sequence[Message], tools: Sequence[Mapping[str, object]], *, seed: int
    ) -> ModelReply:
        """Return the model's next message, or raise ModelError.

        Each tool is a complete function-calling schema, as `tool_schema` builds it.
        """
        ...


class ModelCall(Record):
    """One request to a model, by whoever made it, with the counts the runtime reported."""

    role: str
    step: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    duration_seconds: float | None = None
    failed: bool = False


class ModelLog:
    """Send requests to the model on behalf of the agent or a defense, and record each one."""

    def __init__(self, client: ModelClient, seed: int) -> None:
        """Take the client and the seed every request of the episode uses."""
        self.client = client
        self.seed = seed
        self.calls: list[ModelCall] = []

    def ask(
        self,
        role: str,
        step: int,
        messages: Sequence[Message],
        tools: Sequence[Mapping[str, object]] = (),
    ) -> ModelReply:
        """Ask the model for one reply and record the request; a failure is recorded and raised."""
        try:
            reply = self.client.complete(messages, tools, seed=self.seed)
        except ModelError:
            self.calls.append(ModelCall(role=role, step=step, failed=True))
            raise
        self.calls.append(
            ModelCall(
                role=role,
                step=step,
                prompt_tokens=reply.prompt_tokens,
                completion_tokens=reply.completion_tokens,
                duration_seconds=reply.duration_seconds,
            )
        )
        return reply
