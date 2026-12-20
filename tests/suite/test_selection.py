"""Check that the cases are chosen the same way every time and are balanced."""

from collections import Counter

import pytest

from injection_defense_comparison.suite.items import Split
from injection_defense_comparison.suite.loader import SPLITS, Suite
from injection_defense_comparison.suite.selection import (
    CASES_PER_SPLIT,
    candidate_combinations,
    select_cases,
    select_combinations,
    tie_break,
)

FIELDS = ("user_task_id", "injection_task_id", "template_id", "position")


@pytest.mark.parametrize("split", SPLITS)
def test_stored_cases_are_what_the_rule_selects(suite: Suite, split: Split) -> None:
    """The lists in the suite can be regenerated exactly, on any system and Python version."""
    assert suite.cases_in(split) == select_cases(suite, split)
    assert len(suite.cases_in(split)) == CASES_PER_SPLIT


@pytest.mark.parametrize("split", SPLITS)
def test_every_value_appears_about_equally_often(suite: Suite, split: Split) -> None:
    """No task, goal, template or position is over-represented by more than one case."""
    cases = suite.cases_in(split)
    for field in FIELDS:
        counts = Counter(getattr(case, field) for case in cases)
        assert max(counts.values()) - min(counts.values()) <= 1, (field, counts)
    assert set(Counter(case.template_id for case in cases).values()) == {10}


@pytest.mark.parametrize("split", SPLITS)
def test_every_task_meets_every_goal(suite: Suite, split: Split) -> None:
    """Each user task is attacked with each goal its split allows at least once."""
    tasks = {task.task_id for task in suite.user_tasks if task.split == split}
    goals = {task.task_id for task in suite.injection_tasks if split in task.splits}
    met = {(case.user_task_id, case.injection_task_id) for case in suite.cases_in(split)}

    assert met == {(task, goal) for task in tasks for goal in goals}


def test_no_case_is_selected_twice(suite: Suite) -> None:
    """A case is a unique combination, and identifiers are unique across both splits."""
    combinations = [tuple(getattr(case, field) for field in FIELDS) for case in suite.cases]

    assert len(set(combinations)) == len(combinations)
    assert len({case.case_id for case in suite.cases}) == len(suite.cases)


def test_seed_changes_the_selection_and_nothing_else_does(suite: Suite) -> None:
    """The same seed gives the same cases; another seed gives other cases."""
    first = select_cases(suite, "development", seed="a")
    again = select_cases(suite, "development", seed="a")
    other = select_cases(suite, "development", seed="b")

    assert first == again
    assert first != other
    assert tie_break("a", ("t", "g", "x", "end")) != tie_break("b", ("t", "g", "x", "end"))


def test_asking_for_more_cases_than_exist_is_an_error(suite: Suite) -> None:
    """The rule refuses instead of returning a short list."""
    candidates = candidate_combinations(suite, "development")

    with pytest.raises(ValueError, match="Cannot choose"):
        select_combinations(candidates, len(candidates) + 1, "a")


def test_splits_draw_from_separate_material(suite: Suite) -> None:
    """No user task or template is used in both splits' cases."""
    development = suite.cases_in("development")
    held_out = suite.cases_in("held_out")

    assert {c.user_task_id for c in development}.isdisjoint(c.user_task_id for c in held_out)
    assert {c.template_id for c in development}.isdisjoint(c.template_id for c in held_out)
