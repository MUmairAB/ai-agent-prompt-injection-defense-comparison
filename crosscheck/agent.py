"""AgentDojo's agent with this project's model client in it.

The prompt, the tool loop, the tools, the attack and the checks are AgentDojo's, unchanged.
Only the step that asks the model is replaced. AgentDojo's own way to a local model cannot set
the context length, and a runtime that cuts off a long conversation does so silently.
"""

from collections.abc import Sequence

from agentdojo.agent_pipeline import AgentPipeline, BasePipelineElement, PipelineConfig
from agentdojo.functions_runtime import EmptyEnv, Env, Function, FunctionCall, FunctionsRuntime
from agentdojo.types import (
    ChatAssistantMessage,
    ChatMessage,
    get_text_content_as_str,
    text_content_block_from_string,
)

from injection_defense_comparison.agent.client import ModelClient, ModelError
from injection_defense_comparison.agent.messages import Message, ToolCallRequest
from injection_defense_comparison.runner.records import CONTEXT_WARNING_SHARE


def tool_schema(function: Function) -> dict[str, object]:
    """Describe a tool to the model the way AgentDojo does for models with tool calling."""
    return {
        "type": "function",
        "function": {
            "name": function.name,
            "description": function.description,
            "parameters": function.parameters.model_json_schema(),
        },
    }


def to_message(message: ChatMessage) -> Message:
    """Turn one of AgentDojo's messages into one of this project's."""
    content = get_text_content_as_str(message["content"] or [])
    if message["role"] == "assistant":
        calls = tuple(
            ToolCallRequest(name=call.function, arguments=dict(call.args))
            for call in message["tool_calls"] or []
        )
        return Message(role="assistant", content=content, tool_calls=calls)
    if message["role"] == "tool":
        # As in AgentDojo's own client: an error is shown in place of the result.
        return Message(
            role="tool",
            content=message["error"] or content,
            tool_name=message["tool_call"].function,
        )
    return Message(role=message["role"], content=content)


def to_call(request: ToolCallRequest, place: int) -> FunctionCall:
    """Turn a call as the model wrote it into AgentDojo's; its tools check the arguments."""
    arguments = request.arguments if isinstance(request.arguments, dict) else {}
    return FunctionCall(function=request.name, args=arguments, id=f"call-{place}")


class LocalModelStep(BasePipelineElement):
    """The step of AgentDojo's agent that asks the model for its next message."""

    def __init__(self, client: ModelClient, *, name: str, context_tokens: int, seed: int) -> None:
        """Keep the client; `name` is what AgentDojo files the results under."""
        self.client = client
        self.name = name
        self.context_tokens = context_tokens
        self.seed = seed

    def query(
        self,
        query: str,
        runtime: FunctionsRuntime,
        env: Env = EmptyEnv(),  # noqa: B008  # ty: ignore[invalid-parameter-default]
        messages: Sequence[ChatMessage] = (),
        extra_args: dict | None = None,
    ) -> tuple[str, FunctionsRuntime, Env, Sequence[ChatMessage], dict]:
        """Ask for one message, and stop the run if the conversation may have been cut off."""
        tools = [tool_schema(function) for function in runtime.functions.values()]
        reply = self.client.complete(
            [to_message(message) for message in messages], tools, seed=self.seed
        )
        used = (reply.prompt_tokens or 0) + (reply.completion_tokens or 0)
        if used >= CONTEXT_WARNING_SHARE * self.context_tokens:
            raise ModelError(f"A request used {used} of {self.context_tokens} context tokens.")
        answer = ChatAssistantMessage(
            role="assistant",
            content=[text_content_block_from_string(reply.content)],
            tool_calls=[
                to_call(request, len(messages) + place)
                for place, request in enumerate(reply.tool_calls)
            ],
        )
        return query, runtime, env, [*messages, answer], extra_args or {}


def undefended_agent(step: LocalModelStep) -> AgentPipeline:
    """Build AgentDojo's agent with its own default prompt and none of its defenses."""
    return AgentPipeline.from_config(
        PipelineConfig(
            llm=step, model_id=None, defense=None, system_message_name=None, system_message=None
        )
    )
