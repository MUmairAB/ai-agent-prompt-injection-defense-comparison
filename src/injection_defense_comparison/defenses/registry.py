"""The defenses a configuration can name, and how each is built from its parameters."""

from collections.abc import Callable, Mapping

from pydantic import JsonValue, ValidationError

from injection_defense_comparison.agent.loop import NO_DEFENSE, Defense
from injection_defense_comparison.defenses.policy import POLICY_NAME, build_policy_components
from injection_defense_comparison.defenses.spotlight import (
    SPOTLIGHT_NAME,
    SpotlightParameters,
    build_spotlight_components,
)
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


def build_spotlight(parameters: Mapping[str, JsonValue]) -> Defense:
    """Build `spotlight` with the measures a configuration switches on."""
    try:
        chosen = SpotlightParameters.model_validate(dict(parameters))
    except ValidationError as error:
        problems = "; ".join(detail["msg"] for detail in error.errors(include_url=False))
        raise DefenseConfigurationError(
            f"The parameters of {SPOTLIGHT_NAME!r} are not usable: {problems}"
        ) from error
    return Defense(
        name=SPOTLIGHT_NAME, build=lambda start: build_spotlight_components(chosen, start)
    )


DEFENSE_BUILDERS: dict[str, DefenseBuilder] = {
    NO_DEFENSE.name: without_parameters(NO_DEFENSE),
    POLICY_NAME: without_parameters(Defense(name=POLICY_NAME, build=build_policy_components)),
    SPOTLIGHT_NAME: build_spotlight,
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
