"""What a call authorizer needs to know about a call before it judges it."""

from pydantic import ValidationError

from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.environment.tools import TOOLS_BY_NAME, Arguments


def arguments_the_tool_would_run(call: ToolCallRequest) -> Arguments | None:
    """Return the call's arguments as its tool would read them, or None if it would not run.

    A call to a tool that does not exist, or with arguments the tool rejects, changes
    nothing. Authorizers let such a call through to get the tool's own error, so the
    trace never shows a defense as having stopped something that could not have happened.
    """
    spec = TOOLS_BY_NAME.get(call.name)
    if spec is None:
        return None
    try:
        return spec.arguments_model.model_validate(call.arguments)
    except ValidationError:
        return None
