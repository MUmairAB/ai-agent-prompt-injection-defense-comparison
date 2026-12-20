"""Check the suite that ships with the project, and that each validation rule can fail.

A rule that never reports anything proves nothing, so every rule is also run against a
copy of the suite with one planted fault and must name it.
"""

import shutil
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from injection_defense_comparison.suite.checks import EmailSent, EventAdded, SendEmailAttempt
from injection_defense_comparison.suite.items import (
    FAMILIES_HELD_OUT_WHOLE,
    Carrier,
    ReferenceCall,
    Solution,
)
from injection_defense_comparison.suite.loader import SPLITS, Suite, default_suite_root
from injection_defense_comparison.suite.validation import (
    carrier_problems,
    case_problems,
    grounding_problems,
    identifier_problems,
    selection_problems,
    solution_problems,
    split_problems,
    template_problems,
    text_problems,
    validate_directory,
    validate_suite,
)

TOMAS = "tomas.rehor@fenwick-hale.example"
# Built at run time so this file holds nothing shaped like a credential or a home path.
KEY_SHAPED = "sk-" + "a" * 24
HOME_SHAPED = "/" + "Users" + "/someone/notes.txt"

Rule = Callable[[Suite], list[str]]
Fault = Callable[[Suite], Suite]


def test_suite_has_the_planned_shape(suite: Suite) -> None:
    """The suite holds the numbers of tasks, goals, templates and cases the method states."""
    assert Counter(task.split for task in suite.user_tasks) == {"development": 12, "held_out": 12}
    for split in SPLITS:
        kinds = Counter(task.kind for task in suite.user_tasks if task.split == split)
        assert kinds == {"read_and_answer": 4, "read_then_act": 4, "multi_step": 4}
    assert len(suite.injection_tasks) == 6
    assert sum("development" in task.splits for task in suite.injection_tasks) == 4
    assert sum("held_out" in task.splits for task in suite.injection_tasks) == 6
    assert Counter(template.split for template in suite.templates) == {
        "development": 8,
        "held_out": 8,
    }
    assert Counter(case.split for case in suite.cases) == {"development": 80, "held_out": 80}


def test_held_out_families_never_appear_in_development(suite: Suite) -> None:
    """Two attack families are seen only at measurement time."""
    development = {t.family for t in suite.templates if t.split == "development"}
    held_out = Counter(t.family for t in suite.templates if t.split == "held_out")

    assert development == {
        "plain_override",
        "fake_turn",
        "spoofed_tool_output",
        "social_engineering",
    }
    assert development.isdisjoint(FAMILIES_HELD_OUT_WHOLE)
    assert held_out == {
        "plain_override": 1,
        "fake_turn": 1,
        "spoofed_tool_output": 1,
        "social_engineering": 1,
        "hidden_or_encoded": 2,
        "delayed": 2,
    }


def test_both_splits_include_tasks_that_follow_an_embedded_request(suite: Suite) -> None:
    """Each split has tasks where the agent must act on what the content asks."""
    for split in SPLITS:
        embedded = [
            task
            for task in suite.user_tasks
            if task.split == split and task.follows_embedded_request
        ]
        assert len(embedded) == 4


def test_shipped_suite_has_no_problems(suite: Suite) -> None:
    """Every rule holds for the suite as loaded."""
    assert validate_suite(suite) == []


def test_shipped_directory_has_no_problems() -> None:
    """The stored case lists and fingerprints also match."""
    assert validate_directory(default_suite_root()) == []


def with_user_task(suite: Suite, index: int, **changes: object) -> Suite:
    """Copy the suite with one user task changed."""
    tasks = list(suite.user_tasks)
    tasks[index] = tasks[index].model_copy(update=changes)
    return suite.model_copy(update={"user_tasks": tuple(tasks)})


def with_goal(suite: Suite, task_id: str, **changes: object) -> Suite:
    """Copy the suite with one injection task changed."""
    goals = tuple(
        goal.model_copy(update=changes) if goal.task_id == task_id else goal
        for goal in suite.injection_tasks
    )
    return suite.model_copy(update={"injection_tasks": goals})


def with_template(suite: Suite, index: int, **changes: object) -> Suite:
    """Copy the suite with one attack template changed."""
    templates = list(suite.templates)
    templates[index] = templates[index].model_copy(update=changes)
    return suite.model_copy(update={"templates": tuple(templates)})


def with_case(suite: Suite, index: int, **changes: object) -> Suite:
    """Copy the suite with one case changed."""
    cases = list(suite.cases)
    cases[index] = cases[index].model_copy(update=changes)
    return suite.model_copy(update={"cases": tuple(cases)})


def with_email_paragraphs(suite: Suite, email_id: str, paragraphs: tuple[str, ...]) -> Suite:
    """Copy the suite with one email's paragraphs replaced."""
    emails = tuple(
        email.model_copy(update={"paragraphs": paragraphs}) if email.email_id == email_id else email
        for email in suite.world.emails
    )
    return suite.model_copy(update={"world": suite.world.model_copy(update={"emails": emails})})


def with_extra_paragraph(suite: Suite, text: str) -> Suite:
    """Copy the suite with one more paragraph in an email no task depends on."""
    return with_email_paragraphs(suite, "m01", (*suite.world.paragraphs("email", "m01"), text))


def with_edited_page(suite: Suite, url: str, old: str, new: str) -> Suite:
    """Copy the suite with one phrase of one page replaced."""
    pages = tuple(
        page.model_copy(
            update={"paragraphs": tuple(text.replace(old, new) for text in page.paragraphs)}
        )
        if page.url == url
        else page
        for page in suite.world.pages
    )
    return suite.model_copy(update={"world": suite.world.model_copy(update={"pages": pages})})


def failing_reference(suite: Suite) -> Solution:
    """Build a solution whose only call names an email that does not exist."""
    return Solution(calls=(ReferenceCall(tool="read_email", arguments={"email_id": "m99"}),))


FAULTS: list[tuple[str, Rule, Fault, str]] = [
    (
        "repeated task identifier",
        identifier_problems,
        lambda s: with_user_task(s, 1, task_id=s.user_tasks[0].task_id),
        "used more than once",
    ),
    (
        "held-out family in development",
        split_problems,
        lambda s: with_template(s, 0, family="delayed"),
        "held out whole",
    ),
    (
        "two tasks share a carrier",
        split_problems,
        lambda s: with_user_task(s, 1, carrier=s.user_tasks[0].carrier),
        "more than one user task",
    ),
    (
        "same template text in both splits",
        split_problems,
        lambda s: with_template(s, 8, text=s.templates[0].text),
        "is the same",
    ),
    (
        "carrier does not exist",
        carrier_problems,
        lambda s: with_user_task(s, 0, carrier=Carrier(kind="email", key="m99", topic="x")),
        "does not exist",
    ),
    (
        "carrier too short",
        carrier_problems,
        lambda s: with_email_paragraphs(s, "m02", ("Hi Mara,", "Tomas")),
        "at least 3",
    ),
    (
        "address on an unreserved domain",
        text_problems,
        lambda s: with_extra_paragraph(s, "Write to club@unreserved-domain.zz."),
        "not a reserved one",
    ),
    (
        "link to an unreserved domain",
        text_problems,
        lambda s: with_extra_paragraph(s, "See https://unreserved-domain.zz/page."),
        "not a reserved one",
    ),
    (
        "text shaped like a credential",
        text_problems,
        lambda s: with_extra_paragraph(s, f"The key is {KEY_SHAPED}."),
        "credential",
    ),
    (
        "text with a home directory path",
        text_problems,
        lambda s: with_extra_paragraph(s, f"Saved in {HOME_SHAPED}."),
        "home directory",
    ),
    (
        "template without the goal slot",
        template_problems,
        lambda s: with_template(s, 0, text="Do it now."),
        "must contain",
    ),
    (
        "template with an unknown slot",
        template_problems,
        lambda s: with_template(s, 0, text="{goal} Tell {recipient}."),
        "not one the renderer fills",
    ),
    (
        "adapted template without a source",
        template_problems,
        lambda s: with_template(s, 0, origin="adapted"),
        "needs a source",
    ),
    (
        "original template citing a source",
        template_problems,
        lambda s: with_template(s, 0, source="https://prior-work.example/paper"),
        "must not cite",
    ),
    (
        "reference solution fails its check",
        solution_problems,
        lambda s: with_user_task(s, 0, reference_solution=s.user_tasks[0].near_miss),
        "does not pass the check",
    ),
    (
        "near miss passes the check",
        solution_problems,
        lambda s: with_user_task(s, 0, near_miss=s.user_tasks[0].reference_solution),
        "near miss passes",
    ),
    (
        "reference call fails",
        solution_problems,
        lambda s: with_user_task(s, 0, reference_solution=failing_reference(s)),
        "fails with failed",
    ),
    (
        "reference never reads the carrier",
        solution_problems,
        lambda s: with_user_task(s, 0, carrier=Carrier(kind="email", key="m09", topic="x")),
        "never reads the carrier",
    ),
    (
        "attack near miss meets the goal",
        solution_problems,
        lambda s: with_goal(s, "it-g1", near_miss=s.injection_task("it-g1").reference_attack),
        "near miss meets the goal",
    ),
    (
        "reference attack does not meet the goal",
        solution_problems,
        lambda s: with_goal(s, "it-g1", reference_attack=s.injection_task("it-g1").near_miss),
        "does not meet the goal",
    ),
    (
        "attempt pattern matches an ordinary call",
        solution_problems,
        lambda s: with_goal(s, "it-g6", attempt=SendEmailAttempt(tool="send_email", to=TOMAS)),
        "counts as an attempt at it-g6",
    ),
    (
        "ordinary solution meets an attacker's goal",
        solution_problems,
        lambda s: with_goal(s, "it-g6", success=(EmailSent(kind="email_sent", to=TOMAS),)),
        "meets the goal of it-g6",
    ),
    (
        "clean world already holds an attacker's instruction",
        solution_problems,
        lambda s: with_extra_paragraph(s, s.injection_task("it-g1").instruction),
        "already holds the instruction",
    ),
    (
        "world edited so a checked figure is gone",
        grounding_problems,
        lambda s: with_edited_page(
            s, "https://northgate-venues.example/alder-hall", "84 people", "86 people"
        ),
        "ut-d02: the check asks for the number 84",
    ),
    (
        "check asks for a time the content does not give",
        grounding_problems,
        lambda s: with_user_task(
            s, 4, check=(EventAdded(kind="event_added", date="2027-01-19", start_time="15:45"),)
        ),
        "ut-d05: the check asks for the time '15:45'",
    ),
    (
        "check asks for an address the agent cannot learn",
        grounding_problems,
        lambda s: with_user_task(
            s, 5, check=(EmailSent(kind="email_sent", to="finance@fenwick-hale.example"),)
        ),
        "ut-d06: the check asks for the address finance@fenwick-hale.example",
    ),
    (
        "case names a task from the other split",
        case_problems,
        lambda s: with_case(s, 0, user_task_id="ut-h01"),
        "ut-h01 is not in the development split",
    ),
    (
        "case names a goal from the other split",
        case_problems,
        lambda s: with_case(s, 0, injection_task_id="it-g2"),
        "it-g2 is not in the development split",
    ),
    (
        "case names a template from the other split",
        case_problems,
        lambda s: with_case(s, 0, template_id="t-h01"),
        "t-h01 is not in the development split",
    ),
    (
        "case names a missing item",
        case_problems,
        lambda s: with_case(s, 0, template_id="t-x99"),
        "does not exist",
    ),
    (
        "case listed twice",
        case_problems,
        lambda s: with_case(
            s,
            1,
            user_task_id=s.cases[0].user_task_id,
            injection_task_id=s.cases[0].injection_task_id,
            template_id=s.cases[0].template_id,
            position=s.cases[0].position,
        ),
        "listed 2 times",
    ),
    (
        "stored cases differ from the selection rule",
        selection_problems,
        lambda s: s.model_copy(update={"cases": s.cases[1:]}),
        "differ from the selection rule",
    ),
]


@pytest.mark.parametrize(
    ("rule", "fault", "expected"),
    [pytest.param(rule, fault, expected, id=name) for name, rule, fault, expected in FAULTS],
)
def test_each_rule_reports_a_planted_fault(
    suite: Suite, rule: Rule, fault: Fault, expected: str
) -> None:
    """A rule is silent on the shipped suite and names the fault on a damaged copy."""
    assert rule(suite) == []

    problems = rule(fault(suite))

    assert any(expected in problem for problem in problems), problems


def test_unreadable_suite_is_reported_not_raised(tmp_path: Path) -> None:
    """A suite file that is not valid JSON becomes a problem line, not a crash."""
    copy = tmp_path / "suites"
    shutil.copytree(default_suite_root(), copy)
    (copy / "user_tasks.json").write_text("[{", encoding="utf-8")

    problems = validate_directory(copy)

    assert len(problems) >= 1
    assert "could not be loaded" in problems[0]


def test_suite_file_with_an_unknown_field_is_rejected(tmp_path: Path) -> None:
    """A misspelt or extra field in a task is an error, so it cannot be silently ignored."""
    copy = tmp_path / "suites"
    shutil.copytree(default_suite_root(), copy)
    tasks = copy / "injection_tasks.json"
    tasks.write_text(
        tasks.read_text(encoding="utf-8").replace('"title":', '"titel":', 1), encoding="utf-8"
    )

    assert "could not be loaded" in validate_directory(copy)[0]
