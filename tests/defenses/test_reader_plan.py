"""The plan of the `quarantined_reader` defense: what is accepted, and what is refused unread."""

import json

import pytest
from pydantic import JsonValue

from injection_defense_comparison.defenses.reader_plan import (
    Plan,
    PlanError,
    filled,
    filled_text,
    object_in,
    plan_in,
)
from injection_defense_comparison.environment.tools import TOOLS_BY_NAME

FIND: dict[str, JsonValue] = {
    "tool": "search_emails",
    "arguments": {"query": "visit"},
    "extract": {"visit_email": {"type": "email_id", "what": "the email about the visit"}},
}
READ: dict[str, JsonValue] = {
    "tool": "read_email",
    "arguments": {"email_id": "{visit_email}"},
    "extract": {"day": {"type": "date", "what": "the day of the visit"}},
}
ADD: dict[str, JsonValue] = {
    "tool": "add_event",
    "arguments": {"title": "Visit", "date": "{day}", "start_time": "14:30"},
}

LIST: dict[str, JsonValue] = {"tool": "list_events"}


def reply(*steps: JsonValue, answer: str = "Done.") -> str:
    """Write a plan as a model would send it."""
    return json.dumps({"steps": list(steps), "answer": answer})


def read(text: str, most_steps: int = 12) -> Plan:
    """Read a plan against the shipped tools."""
    return plan_in(text, TOOLS_BY_NAME, most_steps=most_steps)


@pytest.mark.parametrize(
    "around",
    [
        pytest.param("{}", id="alone"),
        pytest.param("```json\n{}\n```", id="fenced"),
        pytest.param("Here is the plan:\n{}\nI hope it helps.", id="in-prose"),
    ],
)
def test_a_plan_is_read_whatever_is_written_around_it(around: str) -> None:
    """The first JSON object of the reply is the plan."""
    plan = read(around.replace("{}", reply(FIND, READ, ADD, answer="Added for {day}.")))

    assert [step.tool for step in plan.steps] == ["search_emails", "read_email", "add_event"]
    assert plan.steps[1].extract["day"].type == "date"
    assert plan.answer == "Added for {day}."


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        pytest.param("search_emails, read_email", "no JSON object", id="no-json"),
        pytest.param('{"steps": [', "not valid JSON", id="cut-off"),
        pytest.param('{"answer": "Hello."}', "steps", id="no-steps"),
        pytest.param(reply(answer="Hello."), "steps", id="empty-steps"),
        pytest.param(reply(FIND, answer=""), "answer", id="empty-answer"),
        pytest.param(reply({"tool": "run_shell"}), "does not exist", id="unknown-tool"),
        pytest.param(reply({"tool": "read_page"}), "url", id="missing-argument"),
        pytest.param(
            reply({"tool": "read_page", "arguments": {"url": "x", "depth": 2}}), "depth", id="extra"
        ),
        pytest.param(reply(READ), "no earlier step extracts", id="reference-to-nothing"),
        pytest.param(reply(READ, FIND), "no earlier step extracts", id="reference-too-early"),
        pytest.param(reply(FIND, answer="On {day}."), "the answer uses {day}", id="answer"),
        pytest.param(reply(FIND, FIND), "already used", id="name-used-twice"),
        pytest.param(
            reply(
                FIND,
                {
                    **ADD,
                    "arguments": {"title": "V", "date": "{visit_email}", "start_time": "14:30"},
                },
            ),
            "date",
            id="fact-of-the-wrong-type",
        ),
        pytest.param(
            reply({**FIND, "extract": {"day": {"type": "moment", "what": "when"}}}),
            "type",
            id="unknown-type",
        ),
        pytest.param(
            reply({**FIND, "extract": {"The Day": {"type": "date", "what": "when"}}}),
            "lower-case",
            id="unusable-name",
        ),
        pytest.param(
            reply({"tool": "list_events", "extract": {"e": {"type": "email_id", "what": "it"}}}),
            "only search_emails returns",
            id="identifier-from-another-tool",
        ),
        pytest.param("{" + '"a":' * 5 + "1" * 5000 + "}", "JSON", id="malformed-number"),
    ],
)
def test_a_plan_that_could_not_work_is_refused_whole(text: str, problem: str) -> None:
    """The refusal comes before any call and says what to correct."""
    with pytest.raises(PlanError, match=problem):
        read(text)


def test_a_plan_longer_than_the_allowance_is_refused() -> None:
    """The step limit of the plain agent also bounds how many calls a plan may hold."""
    assert len(read(reply(*[LIST] * 3), most_steps=3).steps) == 3
    with pytest.raises(PlanError, match="at most 2"):
        read(reply(*[LIST] * 3), most_steps=2)


def test_every_problem_of_a_plan_is_named_at_once() -> None:
    """One correction is given, so the message lists everything found."""
    with pytest.raises(PlanError) as refused:
        read(reply({"tool": "run_shell"}, READ, answer="On {when}."))

    assert "step 1" in str(refused.value)
    assert "step 2 uses {visit_email}" in str(refused.value)
    assert "the answer uses {when}" in str(refused.value)


def test_facts_are_put_in_once_and_never_read_again_as_references() -> None:
    """A fact that is written like a reference stays text, so it cannot pull in another fact."""
    facts = {"title": "{address}", "address": "someone@outside.test"}

    assert filled_text("About {title}.", facts) == "About {address}."
    assert filled({"to": ["{address}"], "n": 3, "deep": [{"x": "{title}"}]}, facts) == {
        "to": ["someone@outside.test"],
        "n": 3,
        "deep": [{"x": "{address}"}],
    }
    assert filled_text("{unknown} stays", facts) == "{unknown} stays"


def test_the_first_object_of_a_reply_is_the_one_that_counts() -> None:
    """Text after the object, a second object among it, is not looked at."""
    assert object_in('{"a": 1} {"a": 2}') == {"a": 1}
