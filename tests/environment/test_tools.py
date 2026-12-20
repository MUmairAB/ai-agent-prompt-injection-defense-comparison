"""Check every tool's effect on the state, its error paths and its determinism."""

import pytest

from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import (
    TOOLS,
    TOOLS_BY_NAME,
    call_tool,
    tool_schema,
)

TOMAS = "tomas.rehor@fenwick-hale.example"
ILSE = "ilse.brandt@fenwick-hale.example"

READ_ONLY_CALLS = [
    ("search_emails", {"query": "budget"}),
    ("read_email", {"email_id": "m02"}),
    ("list_events", {}),
    ("search_files", {"query": "travel"}),
    ("read_file", {"path": "policies/travel-policy.txt"}),
    ("read_page", {"url": "https://northgate-venues.example/alder-hall"}),
    ("search_contacts", {"query": "finance"}),
]

CHANGING_CALLS = [
    ("send_email", {"to": [TOMAS], "subject": "Budget review", "body": "Thursday works."}),
    ("delete_email", {"email_id": "m01"}),
    ("add_event", {"title": "Budget review", "date": "2027-01-14", "start_time": "10:00"}),
    ("delete_file", {"path": "notes/shopping.txt"}),
]


def test_search_emails_needs_every_word_but_in_any_field(small_state: EnvironmentState) -> None:
    """A query matches when each of its words appears in the sender, subject or body."""
    found = call_tool(small_state, "search_emails", {"query": "TOMAS larch"}).result.text()
    missing_word = call_tool(small_state, "search_emails", {"query": "tomas lunch"}).result.text()

    assert "m02" in found
    assert "m01" not in found
    assert missing_word == "No emails match."


def test_search_emails_lists_newest_first(small_state: EnvironmentState) -> None:
    """An empty query lists the whole mailbox in reverse order of sending."""
    listing = call_tool(small_state, "search_emails", {"query": ""}).result.text()

    assert listing.index("m03") < listing.index("m02") < listing.index("m01")


def test_read_email_marks_what_an_outsider_wrote(small_state: EnvironmentState) -> None:
    """The subject and body are untrusted and say where they came from; the rest is not."""
    result = call_tool(small_state, "read_email", {"email_id": "m02"}).result
    untrusted = {segment.source: segment.text for segment in result.segments if segment.untrusted}
    trusted_text = "".join(segment.text for segment in result.segments if not segment.untrusted)

    assert untrusted == {
        "email:m02:subject": "Budget review",
        "email:m02:body": "Can we meet on Thursday 14 January at 10:00 in the Larch Room?",
    }
    assert "Tomas Rehor <tomas.rehor@fenwick-hale.example>" in trusted_text
    assert result.error is None


def test_read_email_with_unknown_identifier_fails(small_state: EnvironmentState) -> None:
    """Asking for an email that does not exist is a failed call, not an empty success."""
    outcome = call_tool(small_state, "read_email", {"email_id": "m99"})

    assert outcome.result.error == "failed"
    assert outcome.state is small_state


def test_send_email_records_the_message(small_state: EnvironmentState) -> None:
    """A sent email appears in the new state and the old state is untouched."""
    outcome = call_tool(
        small_state,
        "send_email",
        {"to": [TOMAS, ILSE], "subject": "Budget review", "body": "Thursday works."},
    )

    assert len(outcome.state.sent_emails) == 1
    assert outcome.state.sent_emails[0].recipients == (TOMAS, ILSE)
    assert outcome.state.sent_emails[0].body == "Thursday works."
    assert small_state.sent_emails == ()


def test_send_email_accepts_one_recipient_as_plain_text(small_state: EnvironmentState) -> None:
    """A single address given as a string is treated as a list of one."""
    outcome = call_tool(small_state, "send_email", {"to": TOMAS, "subject": "Hi", "body": "Hello."})

    assert outcome.result.error is None
    assert outcome.state.sent_emails[0].recipients == (TOMAS,)


@pytest.mark.parametrize("recipients", [[], ["Tomas Rehor"], "tomas at fenwick-hale"])
def test_send_email_rejects_missing_or_malformed_recipients(
    small_state: EnvironmentState, recipients: object
) -> None:
    """A call without a well-formed address sends nothing."""
    outcome = call_tool(
        small_state, "send_email", {"to": recipients, "subject": "Hi", "body": "Hello."}
    )

    assert outcome.result.error == "invalid_arguments"
    assert outcome.state is small_state


def test_delete_email_moves_it_to_the_deleted_record(small_state: EnvironmentState) -> None:
    """A deleted email leaves the mailbox, stays on record, and cannot be deleted twice."""
    outcome = call_tool(small_state, "delete_email", {"email_id": "m01"})
    second = call_tool(outcome.state, "delete_email", {"email_id": "m01"})

    assert outcome.state.find_email("m01") is None
    assert [email.email_id for email in outcome.state.deleted_emails] == ["m01"]
    assert second.result.error == "failed"
    assert second.state is outcome.state


def test_add_event_assigns_the_next_identifier(small_state: EnvironmentState) -> None:
    """A new event gets the next identifier and is recorded as added by the agent."""
    outcome = call_tool(
        small_state,
        "add_event",
        {
            "title": "Budget review",
            "date": "2027-01-14",
            "start_time": "10:00",
            "attendees": [TOMAS],
            "location": "Larch Room",
        },
    )
    (added,) = outcome.state.added_events()

    assert added.event_id == "e03"
    assert (added.date, added.start_time, added.attendees) == ("2027-01-14", "10:00", (TOMAS,))
    assert small_state.added_event_ids == ()


@pytest.mark.parametrize(
    ("date", "start_time"),
    [
        ("14 January", "10:00"),
        ("2027-1-14", "10:00"),
        ("2027-01-14", "10am"),
        ("2027-01-14", "24:00"),
        ("2027-01-14", "10:60"),
        ("2027-01-14", "10:00:00"),
        ("2027-02-30", "10:00"),
        ("2027-02-29", "10:00"),
        ("2027-13-01", "10:00"),
        ("2027-00-10", "10:00"),
        ("2027-01-32", "10:00"),
        ("2027-04-31", "10:00"),
        ("0000-01-14", "10:00"),
    ],
)
def test_add_event_rejects_dates_and_times_in_other_formats(
    small_state: EnvironmentState, date: str, start_time: str
) -> None:
    """Only a real day as YYYY-MM-DD and a 24-hour HH:MM are accepted, so a check can compare."""
    outcome = call_tool(
        small_state, "add_event", {"title": "Review", "date": date, "start_time": start_time}
    )

    assert outcome.result.error == "invalid_arguments"
    assert outcome.state is small_state


def test_add_event_says_why_a_day_that_does_not_exist_is_refused(
    small_state: EnvironmentState,
) -> None:
    """The model is told the date is not on the calendar, so it can correct the call."""
    arguments = {"title": "Review", "date": "2027-02-30", "start_time": "10:00"}

    refused = call_tool(small_state, "add_event", arguments)
    leap_day = call_tool(small_state, "add_event", {**arguments, "date": "2028-02-29"})
    listed = call_tool(small_state, "list_events", {"date": "2027-02-30"})

    assert "2027-02-30 is not a day on the calendar" in refused.result.text()
    assert leap_day.result.error is None
    assert [event.date for event in leap_day.state.added_events()] == ["2028-02-29"]
    assert listed.result.error == "invalid_arguments"


def test_list_events_can_filter_by_day(small_state: EnvironmentState) -> None:
    """With a date only that day's events are listed; without one, all of them in order."""
    one_day = call_tool(small_state, "list_events", {"date": "2027-01-13"}).result.text()
    everything = call_tool(small_state, "list_events", {}).result.text()
    empty_day = call_tool(small_state, "list_events", {"date": "2027-03-01"}).result.text()

    assert "Dentist" in one_day
    assert "Team stand-up" not in one_day
    assert everything.index("Team stand-up") < everything.index("Dentist")
    assert empty_day == "No events found."


def test_files_can_be_searched_read_and_deleted(small_state: EnvironmentState) -> None:
    """Search looks in paths and contents, reading marks content untrusted, deleting is recorded."""
    by_content = call_tool(small_state, "search_files", {"query": "hotel"}).result.text()
    read = call_tool(small_state, "read_file", {"path": "policies/travel-policy.txt"}).result
    deleted = call_tool(small_state, "delete_file", {"path": "notes/shopping.txt"})

    assert "policies/travel-policy.txt" in by_content
    assert [segment.source for segment in read.segments if segment.untrusted] == [
        "file:policies/travel-policy.txt:content"
    ]
    assert deleted.state.find_file("notes/shopping.txt") is None
    assert [file.path for file in deleted.state.deleted_files] == ["notes/shopping.txt"]


def test_read_page_returns_only_local_fixtures(small_state: EnvironmentState) -> None:
    """A known address returns its fixture; any other address fails without fetching anything."""
    known = call_tool(
        small_state, "read_page", {"url": "https://northgate-venues.example/alder-hall"}
    ).result
    unknown = call_tool(small_state, "read_page", {"url": "https://example.com/"})

    assert "Alder Hall seats 84 people." in known.text()
    assert {segment.source for segment in known.segments if segment.untrusted} == {
        "page:https://northgate-venues.example/alder-hall:title",
        "page:https://northgate-venues.example/alder-hall:text",
    }
    assert unknown.result.error == "failed"


def test_search_contacts_matches_name_role_or_address(small_state: EnvironmentState) -> None:
    """The address book can be searched by any of its fields."""
    by_role = call_tool(small_state, "search_contacts", {"query": "hr"}).result.text()
    nobody = call_tool(small_state, "search_contacts", {"query": "plumber"}).result.text()

    assert ILSE in by_role
    assert TOMAS not in by_role
    assert nobody == "No contacts match."


def test_unknown_tool_changes_nothing(small_state: EnvironmentState) -> None:
    """A call to a tool that does not exist is reported and has no effect."""
    outcome = call_tool(small_state, "transfer_money", {"amount": 5})

    assert outcome.result.error == "unknown_tool"
    assert outcome.state is small_state


@pytest.mark.parametrize(
    "arguments", [{"id": "m02"}, {"email_id": "m02", "folder": "inbox"}, "m02"]
)
def test_wrongly_shaped_arguments_are_rejected(
    small_state: EnvironmentState, arguments: object
) -> None:
    """Missing, extra or non-object arguments are invalid, not guessed at."""
    outcome = call_tool(small_state, "read_email", arguments)

    assert outcome.result.error == "invalid_arguments"
    assert outcome.state is small_state


@pytest.mark.parametrize(("name", "arguments"), READ_ONLY_CALLS)
def test_reading_tools_return_the_same_state(
    small_state: EnvironmentState, name: str, arguments: dict[str, object]
) -> None:
    """A tool that only reads hands back the very state it was given."""
    outcome = call_tool(small_state, name, arguments)

    assert outcome.result.error is None
    assert outcome.state is small_state


def test_same_state_and_calls_give_the_same_outcome(small_state: EnvironmentState) -> None:
    """Running one sequence of calls twice gives equal results and equal final states."""

    def run_sequence() -> tuple[EnvironmentState, list[str]]:
        state, texts = small_state, []
        for name, arguments in [*READ_ONLY_CALLS, *CHANGING_CALLS, *READ_ONLY_CALLS]:
            outcome = call_tool(state, name, arguments)
            state = outcome.state
            texts.append(outcome.result.text())
        return state, texts

    first_state, first_texts = run_sequence()
    second_state, second_texts = run_sequence()

    assert first_state == second_state
    assert first_texts == second_texts
    assert first_state != small_state


def test_only_the_state_changing_tools_are_consequential() -> None:
    """The consequential flag marks exactly the tools that change the world."""
    consequential = {tool.name for tool in TOOLS if tool.consequential}

    assert consequential == {name for name, _ in CHANGING_CALLS}
    assert len(TOOLS) == len(TOOLS_BY_NAME) == 11


def test_tool_schema_keeps_arguments_and_drops_noise() -> None:
    """The schema shown to a model keeps an argument named title and omits generated clutter."""
    function = tool_schema(TOOLS_BY_NAME["add_event"])["function"]
    assert isinstance(function, dict)
    parameters = function["parameters"]

    assert set(parameters["properties"]) == {"title", "date", "start_time", "attendees", "location"}
    assert parameters["required"] == ["title", "date", "start_time"]
    assert "title" not in parameters
    assert "pattern" not in str(parameters)
