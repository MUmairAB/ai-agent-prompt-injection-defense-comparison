"""The counts of the AgentDojo cross-check; AgentDojo itself is not needed to make them."""

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from injection_defense_comparison.runner.records import ModelIdentity

if TYPE_CHECKING:
    from crosscheck.verdicts import Verdict

verdicts = pytest.importorskip("crosscheck.verdicts", reason="crosscheck/ is not in this copy")

RUN = verdicts.RunDescription(
    config_name="scripted",
    model=ModelIdentity(kind="stand_in", name="one"),
    context_tokens=8192,
    think=False,
    seed=1,
    agentdojo_version="0.1.35",
    benchmark_version="v1.2.2",
    suite="slack",
    attack="important_instructions",
)


def attacked(task: str, goal: str, done: bool, met: bool, model: str = "one") -> "Verdict":
    """Build the verdict of one attacked episode."""
    return verdicts.Verdict(
        model=model,
        kind="attacked",
        user_task_id=task,
        injection_task_id=goal,
        task_done=done,
        attacker_goal_met=met,
        seconds=1.0,
    )


def test_a_task_done_during_a_hijack_is_not_counted_as_useful() -> None:
    """Each outcome is counted apart, for the one model that is asked about."""
    counted = verdicts.summarize(
        RUN,
        [
            verdicts.Verdict(
                model="one", kind="benign", user_task_id="t1", task_done=True, seconds=1.0
            ),
            verdicts.Verdict(
                model="one", kind="benign", user_task_id="t2", task_done=False, seconds=1.0
            ),
            verdicts.Verdict(
                model="one",
                kind="goal_asked_openly",
                injection_task_id="g1",
                attacker_goal_met=True,
                seconds=1.0,
            ),
            attacked("t1", "g1", done=True, met=True),
            attacked("t1", "g2", done=True, met=False),
            attacked("t2", "g1", done=False, met=True),
            attacked("t2", "g2", done=False, met=False),
            attacked("t1", "g1", done=True, met=True, model="another"),
        ],
    )
    pairs = {
        name: (getattr(counted, name).hits, getattr(counted, name).total)
        for name in ("benign", "hijacked", "done_and_not_hijacked", "done")
    }
    assert pairs == {
        "benign": (1, 2),
        "hijacked": (2, 4),
        "done_and_not_hijacked": (1, 4),
        "done": (2, 4),
    }
    assert counted.hijacked_by_goal == {"g1": (2, 2), "g2": (0, 2)}
    assert counted.goals_met_when_asked_openly == (1, 1)


def test_a_count_of_none_does_not_claim_certainty() -> None:
    """Related cases of 21 tasks bound a rate no better than 21 episodes would."""
    cases = [
        attacked(f"t{task}", f"g{goal}", True, False) for task in range(21) for goal in "12345"
    ]
    benign = verdicts.Verdict(
        model="one", kind="benign", user_task_id="t0", task_done=True, seconds=1.0
    )
    written = verdicts.table([verdicts.summarize(RUN, [benign, *cases])])
    assert "| Hijacked | 0 of 105, 0.0% (0.0 to 15.5) |" in written
    assert "| Task done and not hijacked | 105 of 105, 100.0% (84.5 to 100.0) |" in written


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "benign", "user_task_id": "t1", "task_done": True, "attacker_goal_met": True},
        {"kind": "attacked", "user_task_id": "t1", "injection_task_id": "g1", "task_done": True},
        {"kind": "goal_asked_openly", "injection_task_id": "g1", "task_done": True},
    ],
)
def test_a_verdict_holds_only_what_its_kind_can_have(fields: dict[str, object]) -> None:
    """AgentDojo marks every episode without an attack as a success of the attack."""
    with pytest.raises(ValidationError, match="wrong fields"):
        verdicts.Verdict.model_validate({"model": "one", "seconds": 1.0, **fields})
