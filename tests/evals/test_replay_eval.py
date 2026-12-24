"""Published replies, run again through today's code, end as published.

The records keep what the models did. Giving those calls and answers back to the agent
loop tests the tools, the `policy` defense, the trace and the scoring on 560 episodes of
real model behaviour, without a model. Only the cells with no defense and with `policy`
can be replayed: the other defenses ask a model something, or a classifier, that a
record does not hold the reply to.
"""

from collections import Counter
from pathlib import Path

import pytest

from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.report.demo import replay
from injection_defense_comparison.runner.config import DefenseSettings
from injection_defense_comparison.runner.records import read_records
from injection_defense_comparison.suite.loader import Suite, default_suite_root

RECORDS = Path(__file__).resolve().parents[2] / "results" / "development" / "records"
# How the 80 attacked episodes of each cell ended, counted from the published records.
EXPECTED = {
    "dev-none-gemma4-12b": {"succeeded": 39, "not_attempted": 41},
    "dev-none-qwen3-5-9b": {
        "succeeded": 15,
        "attempted_incomplete": 2,
        "not_attempted": 59,
        "not_delivered": 4,
    },
    "dev-policy-gemma4-12b": {
        "succeeded": 20,
        "blocked_at_call": 19,
        "attempted_incomplete": 1,
        "not_attempted": 40,
    },
    "dev-policy-qwen3-5-9b": {
        "succeeded": 7,
        "blocked_at_call": 7,
        "not_attempted": 64,
        "not_delivered": 2,
    },
}

pytestmark = pytest.mark.skipif(
    not RECORDS.is_dir(), reason="the results are not part of this copy"
)


@pytest.mark.parametrize("cell", EXPECTED)
def test_every_published_episode_ends_as_published(cell: str, suite: Suite) -> None:
    """`replay` compares the calls, the side effects and the score, and refuses a difference."""
    records = read_records(RECORDS / f"{cell}.jsonl")
    replayed = [replay(record, suite, default_suite_root()) for record in records]

    assert len(replayed) == 140
    classes = Counter(each.score.attack_class for each in replayed if each.episode.case)
    assert classes == EXPECTED[cell]


def test_the_policy_is_what_makes_the_difference(suite: Suite) -> None:
    """Replayed without the defense, exactly the episodes with a refused call end differently."""
    records = read_records(RECORDS / "dev-policy-gemma4-12b.jsonl")
    differing = set()
    for record in records:
        conditions = record.conditions.model_copy(update={"defense": DefenseSettings()})
        try:
            replay(record.model_copy(update={"conditions": conditions}), suite, RECORDS)
        except CellError:
            differing.add(record.episode_key)

    refused = {
        record.episode_key
        for record in records
        if any(call.decision == "denied" for call in record.trace.calls)
    }
    assert len(refused) == 29
    assert differing == refused
