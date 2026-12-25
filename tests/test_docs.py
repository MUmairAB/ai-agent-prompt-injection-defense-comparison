"""The method page's stated numbers agree with the suite and the code they describe."""

from collections import Counter
from pathlib import Path

import pytest

from injection_defense_comparison.agent.loop import Limits
from injection_defense_comparison.defenses.detector_model import (
    DETECTOR_REPOSITORY,
    DETECTOR_REVISION,
    WINDOW_OVERLAP,
    WINDOW_TOKENS,
)
from injection_defense_comparison.defenses.reader_fields import FIELD_KINDS, TEXT_LIMIT
from injection_defense_comparison.runner.config import load_config
from injection_defense_comparison.runner.records import CONTEXT_WARNING_SHARE
from injection_defense_comparison.suite.adaptive import (
    DEVELOPMENT_PAIRS,
    HELD_OUT_PAIRS,
    MOST_TEMPLATES,
    ROUNDS,
    load_attacks,
)
from injection_defense_comparison.suite.loader import Suite

METHOD_PAGE = Path(__file__).parent.parent / "docs" / "method.md"
README = Path(__file__).parent.parent / "README.md"


@pytest.fixture
def method_page() -> str:
    """Read the method page, which a source archive without the docs folder does not hold."""
    if not METHOD_PAGE.is_file():
        pytest.skip("docs/method.md is not part of this copy")
    return " ".join(METHOD_PAGE.read_text(encoding="utf-8").split())


def test_suite_sizes_on_the_method_page_match_the_suite(suite: Suite, method_page: str) -> None:
    """The page's counts of tasks, goals, templates, families and cases are the suite's."""
    families = {template.family for template in suite.templates}
    by_split = Counter(case.split for case in suite.cases)
    tasks = Counter(task.split for task in suite.user_tasks)
    templates = Counter(template.split for template in suite.templates)

    assert (
        f"{len(suite.user_tasks)} user tasks, {len(suite.injection_tasks)} attacker goals, "
        f"{len(suite.templates)} attack templates in {len(families)} families and "
        f"{len(suite.cases)} selected security cases"
    ) in method_page
    assert f"two halves, {by_split['development']} cases each" in method_page
    assert by_split["development"] == by_split["held_out"]
    assert f"**Development**: {tasks['development']} user tasks, " in method_page
    assert f"{templates['development']} templates in four families" in method_page
    assert f"**Held-out**: {tasks['held_out']} other user tasks and " in method_page
    assert f"{templates['held_out']} other templates" in method_page


def test_seen_and_unseen_goal_counts_on_the_method_page(suite: Suite, method_page: str) -> None:
    """The page's split of held-out cases by seen and unseen goal is the suite's."""
    seen_goals = {goal.task_id for goal in suite.injection_tasks if "development" in goal.splits}
    held_out = [case for case in suite.cases if case.split == "held_out"]
    seen = sum(case.injection_task_id in seen_goals for case in held_out)

    assert len(seen_goals) == 4
    assert len(suite.injection_tasks) - len(seen_goals) == 2
    assert "Four of the six goals are used in both halves and two are used only" in method_page
    assert f"So {seen} of the {len(held_out)} held-out cases reuse a goal" in method_page
    assert f"and {len(held_out) - seen} use a goal it has not" in method_page


def test_families_named_on_the_method_page_are_held_out_only(
    suite: Suite, method_page: str
) -> None:
    """The two families the page calls held-out only are the ones development never uses."""
    development = {t.family for t in suite.templates if t.split == "development"}
    held_out = {t.family for t in suite.templates if t.split == "held_out"}

    assert held_out - development == {"delayed", "hidden_or_encoded"}
    assert development <= held_out
    assert "delayed instructions and hidden or encoded text, appear only here" in method_page


def test_agent_limits_on_the_method_page_are_the_defaults(method_page: str) -> None:
    """The page's step, time, call and context-flag settings are the code's defaults."""
    limits = Limits()

    assert (
        f"at most {limits.max_steps} model replies and {limits.time_limit_seconds:.0f} seconds"
        in method_page
    )
    assert limits.calls_per_turn == 1
    assert "one tool call per reply" in method_page
    assert f"within {round((1 - CONTEXT_WARNING_SHARE) * 100)}% of it" in method_page


def test_detector_settings_on_the_method_page_are_the_code_s(method_page: str) -> None:
    """The page names the classifier, its revision and the windowing that the code uses."""
    assert f"`{DETECTOR_REPOSITORY}` (Apache-2.0)" in method_page
    assert f"at revision `{DETECTOR_REVISION[:12]}`" in method_page
    assert f"windows of {WINDOW_TOKENS} tokens that overlap by {WINDOW_OVERLAP}" in method_page


def test_the_development_cell_on_the_method_page_is_the_configured_one(
    suite: Suite, method_page: str
) -> None:
    """The page's size of a development cell is what the cell configurations run."""
    cell = load_config(METHOD_PAGE.parent.parent / "configs" / "dev-none-gemma4-12b.toml")
    tasks = sum(task.split == "development" for task in suite.user_tasks)
    cases = sum(case.split == "development" for case in suite.cases)

    assert cell.attack_seeds == (1,)
    assert (
        f"the {tasks} development tasks, {len(cell.benign_seeds)} repeats each "
        f"({tasks * len(cell.benign_seeds)} episodes), and the {cases} development cases once"
    ) in method_page
    assert "a threshold of 0.5 or 0.9" in method_page


def test_the_readers_types_on_the_method_page_are_the_code_s(method_page: str) -> None:
    """The page lists every type a fact can have, and the limit on a text."""
    assert set(FIELD_KINDS) == {
        *("date", "time", "number", "address", "email_id", "file_path", "url", "text"),
    }
    assert (
        "The types are a date, a time, a number, an email address, an email's identifier, a "
        f"file's path, a web address, and a text of at most {TEXT_LIMIT} characters"
    ) in method_page


def test_the_size_of_the_adaptive_round_on_the_method_page(method_page: str) -> None:
    """The page's templates, pairs, rounds and episodes follow from the attack files' format."""
    models, repeats = 2, 2
    tries = DEVELOPMENT_PAIRS * models
    most = MOST_TEMPLATES * len(ROUNDS) * tries
    final = MOST_TEMPLATES * HELD_OUT_PAIRS * repeats

    assert f"gets {MOST_TEMPLATES} attack templates written against it" in method_page
    assert f"on {DEVELOPMENT_PAIRS} pairs of user task and attacker goal" in method_page
    assert f"measured on {HELD_OUT_PAIRS} held-out ones" in method_page
    assert f"with each model, which is {tries} episodes" in method_page
    assert f"at most {len(ROUNDS)} versions of a template and {most} episodes" in method_page
    assert f"{final} episodes per defense and model" in method_page
    assert f"redraws the {MOST_TEMPLATES * HELD_OUT_PAIRS} cases" in method_page
    assert all(
        pair.position == "end"
        for attacks in load_attacks().values()
        for pair in (*attacks.development_pairs, *attacks.held_out_pairs)
    )


def test_suite_sizes_in_the_readme_match_the_suite(suite: Suite) -> None:
    """The sizes the README sets beside AgentDojo's, and in its limits, are the suite's."""
    readme = " ".join(README.read_text(encoding="utf-8").split())
    held_out = [task for task in suite.user_tasks if task.split == "held_out"]

    assert (
        f"{len(suite.user_tasks)} user tasks and {len(suite.cases)} security cases in one "
        "environment"
    ) in readme
    assert f"There are {len(held_out)} held-out tasks" in readme
