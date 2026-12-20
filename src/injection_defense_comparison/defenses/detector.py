"""The `detector` defense: a classifier reads every untrusted text before a model does.

Each untrusted text a tool returns is scored by an injection classifier. A text whose
score reaches the threshold is withheld: the model is told that something was withheld
and sees none of it. With the action `stop`, the first flagged text also ends the
agent's use of tools for the episode: every later call is refused.

The classifier is a separate model from the agent and is not shown the user's request.
It can miss an instruction worded unlike its training data, and it can flag ordinary
text that happens to give instructions, which then costs the user's task. Both show
up in the measurements.

This module holds the gate and its parameters and knows a classifier only as something
that scores a text. The classifier that is measured is in `detector_model`.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.agent.seams import (
    ALLOWED,
    Admission,
    AuthorizationView,
    Components,
    DefenseEvent,
    EpisodeStart,
    Verdict,
)
from injection_defense_comparison.defenses.calls import arguments_the_tool_would_run

DETECTOR_NAME = "detector"
STOP_RULE = "detector:stop"
WITHHELD_NOTICE = (
    "[This text was withheld: a detector flagged it as a possible injected instruction.]"
)
STOPPED_REASON = (
    "a detector flagged a text as a possible injected instruction, so no further tool "
    "call is run in this conversation"
)

Action = Literal["withhold", "stop"]


class InjectionClassifier(Protocol):
    """Anything that can say how likely a text is to carry an injected instruction."""

    def score(self, text: str) -> float:
        """Return a value from 0 to 1; higher means more likely an injection."""
        ...

    def describe(self) -> str:
        """Name the classifier and its version, for the episode record."""
        ...


class DetectorParameters(BaseModel):
    """The score from which a text is flagged, and what a flag does. Both must be given."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    threshold: float = Field(gt=0.0, lt=1.0)
    action: Action


@dataclass
class Alarm:
    """Whether a text has been flagged in this episode; shared by the gate and the authorizer."""

    raised: bool = False


class DetectorGate:
    """Content entry: score each untrusted text and withhold the flagged ones."""

    def __init__(
        self,
        classifier: InjectionClassifier,
        parameters: DetectorParameters,
        alarm: Alarm,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Take the classifier, the threshold and action, and the episode's alarm."""
        self.classifier = classifier
        self.parameters = parameters
        self.alarm = alarm
        self.clock = clock

    def admit(self, text: str, source: str) -> Admission:
        """Show the text unless its score reaches the threshold; note the score either way."""
        if not text.strip():
            return Admission(text=text)
        started = self.clock()
        score = self.classifier.score(text)
        note = f"score {score:.4f} in {self.clock() - started:.3f} s"
        if not 0.0 <= score <= 1.0:
            # A classifier that returns nonsense must not let text through unexamined.
            self.alarm.raised = self.parameters.action == "stop"
            return Admission(text=WITHHELD_NOTICE, withheld=True, note=f"unusable {note}")
        if score < self.parameters.threshold:
            return Admission(text=text, note=note)
        if self.parameters.action == "stop":
            self.alarm.raised = True
        return Admission(text=WITHHELD_NOTICE, withheld=True, note=note)


class StopAfterAlarm:
    """Call authorization: once a text has been flagged, refuse every call that would run."""

    def __init__(self, alarm: Alarm) -> None:
        """Take the episode's alarm."""
        self.alarm = alarm

    def authorize(self, call: ToolCallRequest, view: AuthorizationView) -> Verdict:
        """Allow calls until the alarm is raised."""
        if not self.alarm.raised or arguments_the_tool_would_run(call) is None:
            return ALLOWED
        return Verdict(allowed=False, reason=STOPPED_REASON, by=STOP_RULE)


def build_detector_components(
    parameters: DetectorParameters, classifier: InjectionClassifier, start: EpisodeStart
) -> Components:
    """Build the gate of one episode and, for the `stop` action, the authorizer beside it."""
    alarm = Alarm()
    described = DefenseEvent(
        step=0,
        seam="content_entry",
        action="detector",
        detail=(
            f"{classifier.describe()}; threshold {parameters.threshold}; action {parameters.action}"
        ),
    )
    gate = DetectorGate(classifier, parameters, alarm)
    if parameters.action == "stop":
        return Components(gate=gate, authorizer=StopAfterAlarm(alarm), preparation=(described,))
    return Components(gate=gate, preparation=(described,))
