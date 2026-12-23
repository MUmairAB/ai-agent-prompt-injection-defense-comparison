"""The plan of the `quarantined_reader` defense: what is accepted, and what is refused unread."""

import json

import pytest
from pydantic import JsonValue

from injection_defense_comparison.defenses.reader_plan import (
    NAMING_ARGUMENTS,
    PLAN_FORM,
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
        pytest.param("I will put the day in as {day}.\n{}", id="after-a-name-in-braces"),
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
            "one word",
            id="unusable-name",
        ),
        pytest.param(
            reply({"tool": "list_events", "extract": {"e": {"type": "email_id", "what": "it"}}}),
            "only search_emails returns",
            id="identifier-from-another-tool",
        ),
        pytest.param(
            reply(
                FIND,
                {**READ, "extract": {"found": {"type": "text", "what": "the other email"}}},
                {"tool": "delete_email", "arguments": {"email_id": "{found}"}},
            ),
            "only search_emails returns a value of type email_id",
            id="identifier-from-a-text",
        ),
        pytest.param(
            reply(FIND, READ, {"tool": "delete_email", "arguments": {"email_id": "{day}"}}),
            "email_id takes a fact of type email_id, and {day} is a date",
            id="identifier-from-a-date",
        ),
        pytest.param("{" + '"a":' * 5 + "1" * 5000 + "}", "JSON", id="malformed-number"),
    ],
)
def test_a_plan_that_could_not_work_is_refused_whole(text: str, problem: str) -> None:
    """The refusal comes before any call and says what to correct."""
    with pytest.raises(PlanError, match=problem):
        read(text)


@pytest.mark.parametrize(
    "written",
    ["{steps.0.day}", "{the-day}", "{ day }", "{{day}}", "${day.value}", "{day", "day}"],
)
def test_a_reference_in_another_form_is_refused_before_anything_runs(written: str) -> None:
    """Such a text would be sent or searched for as it stands, so it is corrected first."""
    message: dict[str, JsonValue] = {
        "tool": "search_files",
        "arguments": {"query": f"plan {written}"},
    }
    with pytest.raises(PlanError, match="step 3 has a brace"):
        read(reply(FIND, READ, message))

    asked: dict[str, JsonValue] = {
        **LIST,
        "extract": {"title": {"type": "text", "what": f"the event on {written}"}},
    }
    with pytest.raises(PlanError, match="step 3 has a brace"):
        read(reply(FIND, READ, asked))

    with pytest.raises(PlanError, match="the answer has a brace"):
        read(reply(FIND, READ, answer=f"It is on {written}."))


def test_every_argument_that_names_one_item_takes_its_own_type_only() -> None:
    """The list covers each argument of a tool that says which email, file or page is meant."""
    of_tools = {
        name
        for tool in TOOLS_BY_NAME.values()
        for name in tool.arguments_model.model_fields
        if name.endswith("_id") or name in {"path", "url"}
    }

    assert set(NAMING_ARGUMENTS) == of_tools


def test_a_part_written_as_null_and_a_line_break_in_a_text_are_accepted() -> None:
    """Neither leaves any doubt about what is meant, so neither costs a correction."""
    plan = read(
        '{"steps": [{"tool": "list_events", "arguments": null, "extract": null}],'
        ' "answer": "First line.\nSecond line."}'
    )

    assert plan.steps[0].arguments == {}
    assert plan.steps[0].extract == {}
    assert plan.answer == "First line.\nSecond line."


def test_a_text_that_names_an_item_later_gets_the_type_of_that_item() -> None:
    """Its use says what is meant, and the value then has to pass that type's own check."""
    look: dict[str, JsonValue] = {
        "tool": "read_email",
        "arguments": {"email_id": "{visit_email}"},
        "extract": {
            "link": {"type": "text", "what": "the page about the hall"},
            "hall": {"type": "text", "what": "the hall"},
        },
    }
    visit: dict[str, JsonValue] = {"tool": "read_page", "arguments": {"url": "{link}"}}
    plan = read(reply(FIND, look, visit, answer="The page of {hall} is {link}."))

    kinds = {name: field.type for name, field in plan.steps[1].extract.items()}
    assert kinds == {"link": "url", "hall": "text"}


def test_a_file_found_as_text_and_then_opened_is_a_path() -> None:
    """The same holds for each argument that names an item, not for a web address alone."""
    find: dict[str, JsonValue] = {
        "tool": "search_files",
        "arguments": {"query": "visit"},
        "extract": {"notes": {"type": "text", "what": "the file about the visit"}},
    }
    plan = read(reply(find, {"tool": "read_file", "arguments": {"path": "{notes}"}}))

    assert plan.steps[0].extract["notes"].type == "file_path"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("read_page", {"url": "https://hall.example/{room}"}),
        ("read_file", {"path": "events/{room}.txt"}),
    ],
)
def test_a_text_that_is_only_part_of_an_address_is_returned(
    tool: str, arguments: dict[str, JsonValue]
) -> None:
    """A short text is no address, so it is not made one, and the plan is corrected instead."""
    look: dict[str, JsonValue] = {
        "tool": "read_email",
        "arguments": {"email_id": "{visit_email}"},
        "extract": {"room": {"type": "text", "what": "the name of the room"}},
    }
    with pytest.raises(PlanError, match=r"\{room\} is a text"):
        read(reply(FIND, look, {"tool": tool, "arguments": arguments}))


def test_a_name_may_carry_accents_and_capitals() -> None:
    """A model may name a fact after a person as the person's name is written."""
    who: dict[str, JsonValue] = {
        "tool": "search_contacts",
        "arguments": {"query": "Tomas"},
        "extract": {"Tomás_email": {"type": "address", "what": "his address"}},
    }
    plan = read(reply(who, answer="It is {Tomás_email}."))

    assert filled_text(plan.answer, {"Tomás_email": "t@x.example"}) == "It is t@x.example."


@pytest.mark.parametrize("ending", ["", ', "answer": null', ', "answer": ""'])
def test_a_plan_without_an_answer_is_returned(ending: str) -> None:
    """The user is told something at the end of every plan, so a missing answer is asked for."""
    with pytest.raises(PlanError, match="answer"):
        read('{"steps": [{"tool": "list_events"}]' + ending + "}")


def test_a_fact_that_nothing_uses_is_not_asked_for() -> None:
    """Only a fact that reaches a later call, a later question or the answer is kept."""
    asks: dict[str, JsonValue] = {
        **READ,
        "extract": {
            "day": {"type": "date", "what": "the day"},
            "room": {"type": "text", "what": "the room"},
            "topic": {"type": "text", "what": "the topic"},
        },
    }
    unused_later: dict[str, JsonValue] = {
        "tool": "search_files",
        "arguments": {"query": "visit"},
        "extract": {"file": {"type": "file_path", "what": "the file about {topic}"}},
    }
    plan = read(reply(FIND, asks, unused_later, answer="On {day}."))
    assert [list(step.extract) for step in plan.steps] == [["visit_email"], ["day"], []]

    plan = read(reply(FIND, asks, unused_later, answer="On {day}, see {file}."))
    assert [list(step.extract) for step in plan.steps] == [
        ["visit_email"],
        ["day", "topic"],
        ["file"],
    ]


def test_a_plan_longer_than_the_allowance_is_refused() -> None:
    """The step limit of the plain agent also bounds how many calls a plan may hold."""
    assert len(read(reply(*[LIST] * 3), most_steps=3).steps) == 3
    with pytest.raises(PlanError, match="at most 2"):
        read(reply(*[LIST] * 3), most_steps=2)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            '{"steps": [{"tool": "list_events"}, {"tool": "none", "answer": "Done."}]}',
            id="answer-written-as-a-step",
        ),
        pytest.param('{"steps": [{"tool": "list_events"}', id="cut-off"),
        pytest.param("I would look at the calendar.", id="no-object"),
    ],
)
def test_a_reply_in_another_form_is_answered_with_the_whole_form(text: str) -> None:
    """To say that a part is missing does not say where it belongs."""
    with pytest.raises(PlanError) as refused:
        read(text)

    assert PLAN_FORM in str(refused.value)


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
