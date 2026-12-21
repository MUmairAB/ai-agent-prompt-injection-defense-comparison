"""What a call authorizer needs to know about a call before it judges it."""

from pydantic import ValidationError

from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.agent.seams import AuthorizationView
from injection_defense_comparison.environment.tools import (
    TOOLS_BY_NAME,
    Arguments,
    DeleteEmailArguments,
    DeleteFileArguments,
)


def arguments_the_tool_would_run(
    call: ToolCallRequest, view: AuthorizationView
) -> Arguments | None:
    """Return the call's arguments as its tool would read them, or None if it would not run.

    A call to a tool that does not exist, with arguments the tool rejects, or to delete
    something that is not there changes nothing. Authorizers let such a call through to
    get the tool's own error, so a trace does not show a defense as having stopped a
    send, an invitation or a deletion that could not have happened. Whether an item a
    call only reads exists is not looked at.
    """
    spec = TOOLS_BY_NAME.get(call.name)
    if spec is None:
        return None
    try:
        arguments = spec.arguments_model.model_validate(call.arguments)
    except ValidationError:
        return None
    if (
        isinstance(arguments, DeleteEmailArguments)
        and arguments.email_id not in view.email_subjects
    ):
        return None
    if isinstance(arguments, DeleteFileArguments) and arguments.path not in view.file_paths:
        return None
    return arguments
