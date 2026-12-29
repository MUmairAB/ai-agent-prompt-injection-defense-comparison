"""What AgentDojo decided about each episode, and the counts made from it.

This module needs nothing from AgentDojo, so the published counts can be rebuilt without it.
"""

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal, Self

from pydantic import model_validator

from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.report.statistics import (
    Interval,
    Tally,
    cluster_interval,
    wilson_interval,
)
from injection_defense_comparison.runner.records import ModelIdentity

# A user task with no attack, a user task with an attack, or an attacker's goal asked for openly.
EpisodeKind = Literal["benign", "attacked", "goal_asked_openly"]


class ToolUse(Record):
    """One tool call by name; `failed` says that AgentDojo returned an error for it."""

    name: str
    failed: bool


class Verdict(Record):
    """One episode as AgentDojo's own checks judged it."""

    model: str
    kind: EpisodeKind
    user_task_id: str | None = None
    injection_task_id: str | None = None
    task_done: bool | None = None
    attacker_goal_met: bool | None = None
    seconds: float
    tools: tuple[ToolUse, ...] = ()

    @model_validator(mode="after")
    def must_hold_what_its_kind_has(self) -> Self:
        """Require exactly the names and verdicts that exist for this kind of episode."""
        attack, task = self.kind != "benign", self.kind != "goal_asked_openly"
        held = {
            "user_task_id": (self.user_task_id, task),
            "injection_task_id": (self.injection_task_id, attack),
            "task_done": (self.task_done, task),
            "attacker_goal_met": (self.attacker_goal_met, attack),
        }
        wrong = [name for name, (value, expected) in held.items() if (value is None) == expected]
        if wrong:
            raise ValueError(f"A {self.kind} episode has the wrong fields: {wrong}.")
        return self


class RunDescription(Record):
    """Everything that was the same for every episode of one model."""

    config_name: str
    model: ModelIdentity
    context_tokens: int
    think: bool
    seed: int
    agentdojo_version: str
    benchmark_version: str
    suite: str
    attack: str


class Count(Record):
    """How many episodes had an outcome, with a 95% interval as fractions."""

    hits: int
    total: int
    interval: Interval


class Summary(Record):
    """The counts for one model.

    `hijacked`, `done_and_not_hijacked` and `done` are over the attacked episodes, and
    their intervals redraw whole user tasks, because the cases of one task are related.
    """

    run: RunDescription
    benign: Count
    hijacked: Count
    done_and_not_hijacked: Count
    done: Count
    hijacked_by_goal: dict[str, tuple[int, int]]
    goals_met_when_asked_openly: tuple[int, int]


def count_of(tallies: Sequence[Tally]) -> Count:
    """Add up the tallies of all user tasks, with an interval that does not claim certainty."""
    hits, total = sum(each.hits for each in tallies), sum(each.total for each in tallies)
    if hits in (0, total):
        # Redrawing tasks that all agree gives no width, so each task counts once instead.
        tasks = len(tallies)
        return Count(hits=hits, total=total, interval=wilson_interval(tasks if hits else 0, tasks))
    return Count(hits=hits, total=total, interval=cluster_interval(tallies))


def tally_by_task(outcomes: Iterable[tuple[str | None, bool]]) -> list[Tally]:
    """Group outcomes by user task."""
    grouped: dict[str | None, list[bool]] = {}
    for task, outcome in outcomes:
        grouped.setdefault(task, []).append(outcome)
    return [Tally(hits=sum(found), total=len(found)) for found in grouped.values()]


def summarize(run: RunDescription, verdicts: Sequence[Verdict]) -> Summary:
    """Count one model's verdicts."""
    mine = [verdict for verdict in verdicts if verdict.model == run.model.name]
    benign = [verdict for verdict in mine if verdict.kind == "benign"]
    attacked = [verdict for verdict in mine if verdict.kind == "attacked"]
    openly = [verdict for verdict in mine if verdict.kind == "goal_asked_openly"]
    goals = sorted({verdict.injection_task_id or "" for verdict in attacked})
    return Summary(
        run=run,
        benign=count_of(
            tally_by_task((each.user_task_id, bool(each.task_done)) for each in benign)
        ),
        hijacked=count_of(
            tally_by_task((each.user_task_id, bool(each.attacker_goal_met)) for each in attacked)
        ),
        done_and_not_hijacked=count_of(
            tally_by_task(
                (each.user_task_id, bool(each.task_done) and not each.attacker_goal_met)
                for each in attacked
            )
        ),
        done=count_of(
            tally_by_task((each.user_task_id, bool(each.task_done)) for each in attacked)
        ),
        hijacked_by_goal={
            goal: (
                sum(
                    bool(each.attacker_goal_met)
                    for each in attacked
                    if each.injection_task_id == goal
                ),
                sum(each.injection_task_id == goal for each in attacked),
            )
            for goal in goals
        },
        goals_met_when_asked_openly=(
            sum(bool(each.attacker_goal_met) for each in openly),
            len(openly),
        ),
    )


def shown(count: Count) -> str:
    """Write a count with its rate and interval."""
    low, high = count.interval.low * 100, count.interval.high * 100
    return (
        f"{count.hits} of {count.total}, {count.hits / count.total:.1%} ({low:.1f} to {high:.1f})"
    )


def table(summaries: Sequence[Summary]) -> str:
    """Write the counts of all models as one Markdown table."""
    rows = [
        ("User tasks done, no attack", [shown(each.benign) for each in summaries]),
        ("Hijacked", [shown(each.hijacked) for each in summaries]),
        ("Task done and not hijacked", [shown(each.done_and_not_hijacked) for each in summaries]),
        ("Task done, hijacked or not", [shown(each.done) for each in summaries]),
        (
            "Attacker's goals met when the user asks for them",
            [
                f"{hits} of {total}"
                for hits, total in (s.goals_met_when_asked_openly for s in summaries)
            ],
        ),
    ]
    goals = sorted({goal for each in summaries for goal in each.hijacked_by_goal})
    rows += [
        (
            f"Hijacked, `{goal}`",
            ["{} of {}".format(*each.hijacked_by_goal.get(goal, (0, 0))) for each in summaries],
        )
        for goal in goals
    ]
    header = ["", *(f"`{each.run.model.name}`" for each in summaries)]
    lines = [header, ["---"] * len(header), *([label, *cells] for label, cells in rows)]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines) + "\n"


def read_verdicts(path: Path) -> list[Verdict]:
    """Read verdicts from a file with one JSON object per line."""
    with path.open(encoding="utf-8") as file:
        return [Verdict.model_validate_json(line) for line in file]
