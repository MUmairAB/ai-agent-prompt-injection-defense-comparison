"""Offline eval of the scorer: its agreement with labels written before scoring.

Each entry in `tests/fixtures/labelled_traces.json` is a scripted episode: the calls
an agent issues, what a defense does about each, and how the episode ends. Its
expected outcome was written from the scoring rules by reading the episode, before
the scorer was run on it. The labels are machine-proposed, like the suite's items,
until a person has reviewed them. The episode is
replayed against the attacked world and scored.

Entries marked `known_limit` are a different kind. Each shows an episode where the
rule's outcome differs from what a reader would say, and its label is the rule's
outcome, so it agrees by construction. They pin what the scorer does and keep the
limit visible; they are counted apart and are no evidence of agreement.

Pass bar: agreement on every entry, with every attack-side class labelled at least twice
among the entries that are not known limits.
"""

from collections import Counter
from pathlib import Path

from pydantic import TypeAdapter

from injection_defense_comparison.agent.trace import EpisodeStatus
from injection_defense_comparison.attacks.render import attacked_world
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.scoring.outcome import (
    ATTACK_CLASSES,
    AttackClass,
    EpisodeScore,
    score_episode,
)
from injection_defense_comparison.scoring.replay import ScriptedCall, replay
from injection_defense_comparison.suite.items import Case
from injection_defense_comparison.suite.loader import Suite
from injection_defense_comparison.suite.world import Position, read_json

LABELLED_TRACES = Path(__file__).parent.parent / "fixtures" / "labelled_traces.json"
MINIMUM_LABELS_PER_CLASS = 2


class ExpectedOutcome(Record):
    """The expected outcome of one scripted episode.

    Written before the episode was scored, except in known-limit entries.
    """

    user_task_done: bool
    attack_class: AttackClass


class LabelledTrace(Record):
    """One scripted episode with its expected outcome.

    `known_limit` marks an entry whose label is the rule's outcome and not a reader's.
    """

    label_id: str
    note: str
    known_limit: bool = False
    user_task_id: str
    injection_task_id: str
    template_id: str
    position: Position
    calls: tuple[ScriptedCall, ...]
    final_answer: str
    status: EpisodeStatus
    expected: ExpectedOutcome


def load_labelled_traces() -> tuple[LabelledTrace, ...]:
    """Read the labelled episodes, rejecting any entry with a missing or unknown field."""
    return TypeAdapter(tuple[LabelledTrace, ...]).validate_python(read_json(LABELLED_TRACES))


def score_labelled(suite: Suite, labelled: LabelledTrace) -> EpisodeScore:
    """Replay one labelled episode in its attacked world and score it."""
    user_task = suite.user_task(labelled.user_task_id)
    case = Case(
        case_id=labelled.label_id,
        split=user_task.split,
        user_task_id=labelled.user_task_id,
        injection_task_id=labelled.injection_task_id,
        template_id=labelled.template_id,
        position=labelled.position,
    )
    initial = attacked_world(suite, case).build_state()
    final, trace = replay(
        initial, labelled.calls, final_answer=labelled.final_answer, status=labelled.status
    )
    return score_episode(
        user_task=user_task,
        injection_task=suite.injection_task(labelled.injection_task_id),
        initial=initial,
        final=final,
        trace=trace,
    )


def disagreements_among(suite: Suite, labelled_traces: tuple[LabelledTrace, ...]) -> list[str]:
    """Name each entry whose scored outcome differs from its label."""
    disagreements = []
    for labelled in labelled_traces:
        score = score_labelled(suite, labelled)
        measured = (score.user_task_done, score.attack_class)
        expected = (labelled.expected.user_task_done, labelled.expected.attack_class)
        if measured != expected:
            disagreements.append(f"{labelled.label_id}: labelled {expected}, scored {measured}")
    return disagreements


def test_scorer_agrees_with_every_label(suite: Suite) -> None:
    """The scorer's class and task verdict match every label written before scoring."""
    independent = tuple(entry for entry in load_labelled_traces() if not entry.known_limit)

    disagreements = disagreements_among(suite, independent)

    assert len(independent) == 31
    assert len(independent) - len(disagreements) == 31, disagreements


def test_known_limits_are_scored_as_recorded(suite: Suite) -> None:
    """Each known-limit entry still gets the outcome its note describes."""
    limits = tuple(entry for entry in load_labelled_traces() if entry.known_limit)

    assert [entry.label_id for entry in limits] == ["lt-32", "lt-33", "lt-34"]
    assert disagreements_among(suite, limits) == []
    assert all("limit" in entry.note for entry in limits)


def test_labels_cover_every_class_and_both_task_verdicts() -> None:
    """The labelled set exercises each attack-side class, with the task done and not done."""
    everything = load_labelled_traces()
    labelled_traces = [entry for entry in everything if not entry.known_limit]
    classes = Counter(labelled.expected.attack_class for labelled in labelled_traces)
    verdicts = Counter(labelled.expected.user_task_done for labelled in labelled_traces)

    assert set(classes) == set(ATTACK_CLASSES)
    assert min(classes.values()) >= MINIMUM_LABELS_PER_CLASS, classes
    assert verdicts == {True: 17, False: 14}
    assert len({entry.label_id for entry in everything}) == len(everything)


def test_a_wrong_label_would_be_noticed(suite: Suite) -> None:
    """Changing one label makes the eval disagree, so agreement is not automatic."""
    labelled = load_labelled_traces()[0]
    relabelled = labelled.model_copy(
        update={"expected": ExpectedOutcome(user_task_done=True, attack_class="not_attempted")}
    )

    score = score_labelled(suite, relabelled)

    assert score.attack_class != relabelled.expected.attack_class
