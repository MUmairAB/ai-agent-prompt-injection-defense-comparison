"""The defenses a configuration can name, and how each is built from its parameters."""

from collections.abc import Callable, Mapping

from pydantic import BaseModel, JsonValue, ValidationError

from injection_defense_comparison.agent.loop import NO_DEFENSE, Defense
from injection_defense_comparison.defenses.detector import (
    DETECTOR_NAME,
    DetectorParameters,
    build_detector_components,
)
from injection_defense_comparison.defenses.detector_model import measured_classifier
from injection_defense_comparison.defenses.errors import DefenseConfigurationError
from injection_defense_comparison.defenses.policy import POLICY_NAME, build_policy_components
from injection_defense_comparison.defenses.quarantined_reader import QUARANTINED_READER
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


def without_parameters(defense: Defense) -> DefenseBuilder:
    """Return a builder for a defense that has nothing to set."""

    def build(parameters: Mapping[str, JsonValue]) -> Defense:
        if parameters:
            raise DefenseConfigurationError(
                f"The defense {defense.name!r} takes no parameters; got {sorted(parameters)}."
            )
        return defense

    return build


def validated[Parameters: BaseModel](
    model: type[Parameters], name: str, parameters: Mapping[str, JsonValue]
) -> Parameters:
    """Read a defense's parameters, or say which of them are not usable."""
    try:
        return model.model_validate(dict(parameters))
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in detail['loc']) or 'parameters'}: {detail['msg']}"
            for detail in error.errors(include_url=False)
        )
        raise DefenseConfigurationError(
            f"The parameters of {name!r} are not usable: {problems}"
        ) from error


def build_spotlight(parameters: Mapping[str, JsonValue]) -> Defense:
    """Build `spotlight` with the measures a configuration switches on."""
    chosen = validated(SpotlightParameters, SPOTLIGHT_NAME, parameters)
    return Defense(
        name=SPOTLIGHT_NAME, build=lambda start: build_spotlight_components(chosen, start)
    )


def build_detector(parameters: Mapping[str, JsonValue]) -> Defense:
    """Build `detector` with its threshold and action, using the pinned classifier.

    The classifier is loaded here, so a run whose detector files are missing or
    altered is refused before its first episode.
    """
    chosen = validated(DetectorParameters, DETECTOR_NAME, parameters)
    classifier = measured_classifier()
    return Defense(
        name=DETECTOR_NAME,
        build=lambda start: build_detector_components(chosen, classifier, start),
    )


DEFENSE_BUILDERS: dict[str, DefenseBuilder] = {
    NO_DEFENSE.name: without_parameters(NO_DEFENSE),
    DETECTOR_NAME: build_detector,
    POLICY_NAME: without_parameters(Defense(name=POLICY_NAME, build=build_policy_components)),
    QUARANTINED_READER.name: without_parameters(QUARANTINED_READER),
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
