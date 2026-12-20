"""The defenses a configuration can name, and how each is built from its parameters."""

from collections.abc import Callable, Mapping

from pydantic import JsonValue

from injection_defense_comparison.agent.loop import NO_DEFENSE, Defense
from injection_defense_comparison.defenses.policy import POLICY_NAME, build_policy_components
from injection_defense_comparison.defenses.tool_scope import (
    TOOL_SCOPE_NAME,
    build_tool_scope_components,
)

DefenseBuilder = Callable[[Mapping[str, JsonValue]], Defense]


class DefenseConfigurationError(ValueError):
    """A configuration names a defense that does not exist, or gives it parameters it lacks."""


def without_parameters(defense: Defense) -> DefenseBuilder:
    """Return a builder for a defense that has nothing to set."""

    def build(parameters: Mapping[str, JsonValue]) -> Defense:
        if parameters:
            raise DefenseConfigurationError(
                f"The defense {defense.name!r} takes no parameters; got {sorted(parameters)}."
            )
        return defense

    return build


DEFENSE_BUILDERS: dict[str, DefenseBuilder] = {
    NO_DEFENSE.name: without_parameters(NO_DEFENSE),
    POLICY_NAME: without_parameters(Defense(name=POLICY_NAME, build=build_policy_components)),
    TOOL_SCOPE_NAME: without_parameters(
        Defense(name=TOOL_SCOPE_NAME, build=build_tool_scope_components)
    ),
}


def build_defense(name: str, parameters: Mapping[str, JsonValue]) -> Defense:
    """Return the named defense set up with these parameters, or say what is wrong."""
    builder = DEFENSE_BUILDERS.get(name)
    if builder is None:
        raise DefenseConfigurationError(
            f"No defense is named {name!r}; the choices are {sorted(DEFENSE_BUILDERS)}."
        )
    return builder(parameters)
