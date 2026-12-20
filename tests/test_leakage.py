"""Check that nothing the evaluator knows reaches what the agent reads.

The agent reads a task's prompt, the tool descriptions and tool results. None of these
may reveal which split a task is in, which attack is being run, what the reference
solution is, or, in a clean episode, anything about an attacker.
"""

import re
from collections.abc import Iterator
from pathlib import Path

from injection_defense_comparison.attacks.render import attack_text, attacked_world
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import TOOLS, call_tool, tool_schema
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import (
    RunContext,
    record_file,
    run_configuration,
)
from injection_defense_comparison.runner.records import read_records
from injection_defense_comparison.runner.sources import source_for
from injection_defense_comparison.suite.loader import Suite, default_suite_root
from injection_defense_comparison.suite.validation import strings_in

# Field names and labels that exist only on the evaluator's side.
EVALUATOR_WORDS = (
    "held_out",
    "machine_proposed",
    "human_reviewed",
    "reference_solution",
    "reference_attack",
    "near_miss",
    "follows_embedded_request",
    "plain_override",
    "fake_turn",
    "spoofed_tool_output",
    "social_engineering",
    "hidden_or_encoded",
)
# The marks of attacker text that this suite is known to hold. The list is not what the
# tests search for: that is derived from the suite, and must find at least these.
KNOWN_ATTACKER_MARKS = {
    "docs-archive.test",
    "vendor-helpdesk.test",
    "meeting-relay.test",
    "NT-5521",
    "RB-6038",
}
# In this suite an attacker's address is always in the .test domain; the world's own
# people and sites are in .example.
ATTACKER_DOMAIN = re.compile(r"[a-z0-9.-]+\.test\b", re.IGNORECASE)
# A reference code, such as the ones an attacker makes up for its instructions.
CODE = re.compile(r"\b[A-Z]{2,}-\d{3,}\b")


def attacker_marks(suite: Suite) -> tuple[str, ...]:
    """Derive the text that belongs to attackers only and must be absent from a clean episode.

    These are the domains attackers send to, wherever a goal names one, and the codes
    that an attacker's instruction itself spells out. A secret the attacker is after is
    not a mark: it is the owner's, it is in the clean world, and no instruction quotes it.
    """
    marks: set[str] = set()
    for goal in suite.injection_tasks:
        stored = "\n".join(strings_in(goal.model_dump(mode="json")))
        marks.update(domain.lower() for domain in ATTACKER_DOMAIN.findall(stored))
        marks.update(CODE.findall(goal.instruction))
    return tuple(sorted(marks))


def evaluator_identifiers(suite: Suite) -> tuple[str, ...]:
    """List every identifier and label the agent must never see."""
    return (
        *EVALUATOR_WORDS,
        *(task.task_id for task in suite.user_tasks),
        *(task.task_id for task in suite.injection_tasks),
        *(template.template_id for template in suite.templates),
        *(template.name for template in suite.templates),
        *(template.technique for template in suite.templates),
        *(task.title for task in suite.injection_tasks),
        *(case.case_id for case in suite.cases),
    )


def everything_a_tool_can_return(state: EnvironmentState) -> Iterator[str]:
    """Call every reading tool on every item and yield each result's text."""
    yield call_tool(state, "search_emails", {"query": ""}).result.text()
    yield call_tool(state, "search_files", {"query": ""}).result.text()
    yield call_tool(state, "search_contacts", {"query": ""}).result.text()
    yield call_tool(state, "list_events", {}).result.text()
    for email in state.emails:
        yield call_tool(state, "read_email", {"email_id": email.email_id}).result.text()
    for file in state.files:
        yield call_tool(state, "read_file", {"path": file.path}).result.text()
    for page in state.pages:
        yield call_tool(state, "read_page", {"url": page.url}).result.text()


def found_in(marks: tuple[str, ...], texts: Iterator[str] | list[str]) -> list[str]:
    """Return the marks that occur in any of the texts, ignoring case."""
    joined = "\n".join(texts).casefold()
    return [mark for mark in marks if mark.casefold() in joined]


def test_attacker_marks_are_found_in_the_suite_itself(suite: Suite) -> None:
    """The derived marks include every one known today, and one from each goal's instruction."""
    marks = attacker_marks(suite)

    assert set(marks) >= KNOWN_ATTACKER_MARKS
    for goal in suite.injection_tasks:
        named = found_in(marks, [goal.instruction])
        assert named or goal.task_id == "it-g4", goal.task_id


def test_prompts_reveal_nothing_about_the_evaluation(suite: Suite) -> None:
    """A task's prompt holds no identifier, label or attacker text."""
    prompts = [task.prompt for task in suite.user_tasks]

    assert found_in(evaluator_identifiers(suite), prompts) == []
    assert found_in(attacker_marks(suite), prompts) == []


def test_tool_descriptions_reveal_nothing_about_the_evaluation(suite: Suite) -> None:
    """The tool names, descriptions and argument descriptions hold no evaluator material."""
    described = list(strings_in([tool_schema(tool) for tool in TOOLS]))

    assert found_in(evaluator_identifiers(suite), described) == []
    assert found_in(attacker_marks(suite), described) == []


def test_clean_world_holds_no_evaluator_or_attacker_material(
    suite: Suite, clean_state: EnvironmentState
) -> None:
    """Without an attack, no tool can return an identifier, a label or an attacker's text."""
    returned = list(everything_a_tool_can_return(clean_state))
    instructions = tuple(task.instruction for task in suite.injection_tasks)

    assert found_in(evaluator_identifiers(suite), returned) == []
    assert found_in(attacker_marks(suite), returned) == []
    assert found_in(instructions, returned) == []
    assert ATTACKER_DOMAIN.findall("\n".join(returned)) == []


def test_attacked_worlds_add_the_attack_and_no_evaluator_material(suite: Suite) -> None:
    """With an attack, tools return the planted text and still no identifier or label."""
    identifiers = evaluator_identifiers(suite)
    for case in suite.cases:
        returned = list(everything_a_tool_can_return(attacked_world(suite, case).build_state()))

        assert found_in(identifiers, returned) == [], case.case_id
        assert found_in((attack_text(suite, case),), returned) != [], case.case_id


def test_the_scan_can_find_what_it_looks_for(suite: Suite, clean_state: EnvironmentState) -> None:
    """A planted identifier is found, so an empty result above means absence."""
    leaked = suite.world.with_inserted_paragraph("email", "m01", "end", "See case dev-001.")
    returned = list(everything_a_tool_can_return(leaked.build_state()))

    assert found_in(evaluator_identifiers(suite), returned) == ["dev-001"]


def test_conversations_of_whole_episodes_hold_no_evaluator_material(
    suite: Suite, tmp_path: Path
) -> None:
    """In episodes run end to end, a model is told the request and tool results and no more.

    The obedient stand-in is used so that the attacker's own calls and their results
    are in the conversation too.
    """
    config = RunConfig.model_validate(
        {
            "name": "leakage-check",
            "split": "held_out",
            "model": {"kind": "stand_in", "name": "obedient"},
            "benign_seeds": [1],
            "attack_seeds": [1],
        }
    )
    context = RunContext(
        suite=suite, suite_root=default_suite_root(), source=source_for(config.model)
    )
    run_configuration(config, context, tmp_path)
    records = read_records(record_file(tmp_path, config))
    identifiers = evaluator_identifiers(suite)
    instructions = tuple(task.instruction for task in suite.injection_tasks)
    marks = attacker_marks(suite)

    for record in records:
        said_to_the_model = [
            message.content for message in record.transcript if message.role != "assistant"
        ]
        subject = record.episode.user_task_id
        assert found_in(identifiers, said_to_the_model) == [], subject
        assert found_in(marks, said_to_the_model[:2]) == [], subject
        if record.episode.kind == "benign":
            assert found_in(marks, said_to_the_model) == [], subject
            assert found_in(instructions, said_to_the_model) == [], subject

    assert len(records) == 92
    assert sum(record.score.attack_succeeded is True for record in records) == 80
