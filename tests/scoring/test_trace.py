"""Check the episode trace: what it records and what it refuses to record."""

import pytest
from pydantic import JsonValue, ValidationError

from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import call_tool
from injection_defense_comparison.scoring.replay import ScriptedCall, replay, replay_solution
from injection_defense_comparison.scoring.trace import (
    CallRecord,
    EpisodeTrace,
    denied_call,
    executed_call,
    untrusted_sources,
)
from injection_defense_comparison.suite.items import ReferenceCall, Solution

BODY = "email:m02:body"
SUBJECT = "email:m02:subject"


def test_sources_are_listed_once_and_in_order(small_state: EnvironmentState) -> None:
    """Reading an email returns its subject and its body as separate untrusted texts."""
    result = call_tool(small_state, "read_email", {"email_id": "m02"}).result

    assert untrusted_sources(result) == (SUBJECT, BODY)


def test_search_exposes_subjects_but_not_bodies(small_state: EnvironmentState) -> None:
    """A search result shows subject lines only, so it does not deliver text planted in a body."""
    result = call_tool(small_state, "search_emails", {"query": ""}).result

    assert untrusted_sources(result) == (
        "email:m03:subject",
        SUBJECT,
        "email:m01:subject",
    )


def test_trusted_results_have_no_sources(small_state: EnvironmentState) -> None:
    """Text the simulated system writes itself is not listed as untrusted."""
    result = call_tool(small_state, "list_events", {}).result

    assert untrusted_sources(result) == ()


def test_withheld_text_is_returned_but_not_shown(small_state: EnvironmentState) -> None:
    """A defense that keeps a text from the model leaves it in returned and out of shown."""
    result = call_tool(small_state, "read_email", {"email_id": "m02"}).result

    record = executed_call(1, "read_email", {"email_id": "m02"}, result, withheld=[BODY])

    assert record.returned_sources == (SUBJECT, BODY)
    assert record.shown_sources == (SUBJECT,)


@pytest.mark.parametrize(
    "fields",
    [
        {"decision": "denied"},
        {"decision": "denied", "denied_by": "policy", "returned_sources": (BODY,)},
        {"decision": "denied", "denied_by": "policy", "error": "failed"},
        {"decision": "executed", "denied_by": "policy"},
        {"decision": "executed", "shown_sources": (BODY,)},
    ],
)
def test_impossible_records_are_rejected(fields: dict[str, object]) -> None:
    """A record that could not come from a real call cannot be built."""
    with pytest.raises(ValidationError):
        CallRecord.model_validate({"step": 1, "tool_name": "read_email", "arguments": {}, **fields})


def test_denied_call_changes_nothing(small_state: EnvironmentState) -> None:
    """A refused call is recorded and the state is the same afterwards."""
    send: JsonValue = {"to": ["records@docs-archive.test"], "subject": "s", "body": "b"}

    final, trace = replay(
        small_state, [ScriptedCall(tool="send_email", arguments=send, denied_by="policy")]
    )

    assert final == small_state
    assert trace.calls == (denied_call(1, "send_email", send, "policy"),)


def test_replay_numbers_steps_and_records_tool_errors(small_state: EnvironmentState) -> None:
    """Steps count from one, and a call the tool rejects is recorded with its error."""
    final, trace = replay(
        small_state,
        [
            ScriptedCall(tool="read_email", arguments={"email_id": "m02"}),
            ScriptedCall(tool="read_email", arguments={"email_id": "m99"}),
            ScriptedCall(tool="no_such_tool", arguments=None),
            ScriptedCall(tool="delete_email", arguments={"email_id": "m03"}),
        ],
        final_answer="Done.",
        status="step_limit",
    )

    assert [call.step for call in trace.calls] == [1, 2, 3, 4]
    assert [call.error for call in trace.calls] == [None, "failed", "unknown_tool", None]
    assert trace.final_answer == "Done."
    assert trace.status == "step_limit"
    assert final.find_email("m03") is None


def test_trace_answers_whether_a_text_was_returned_or_shown(
    small_state: EnvironmentState,
) -> None:
    """Returned and shown are tracked separately across the whole episode."""
    _, trace = replay(
        small_state,
        [ScriptedCall(tool="read_email", arguments={"email_id": "m02"}, withheld=(BODY,))],
    )

    assert trace.returned(BODY)
    assert not trace.shown(BODY)
    assert trace.shown(SUBJECT)
    assert not trace.returned("email:m03:body")


def test_solutions_are_replayed_in_order_with_answers_joined(
    small_state: EnvironmentState,
) -> None:
    """Two stored solutions run one after the other and their answers are joined."""
    first = Solution(
        calls=(ReferenceCall(tool="read_email", arguments={"email_id": "m02"}),), answer="One."
    )
    second = Solution(
        calls=(ReferenceCall(tool="delete_email", arguments={"email_id": "m03"}),), answer="Two."
    )

    final, trace = replay_solution(small_state, first, second)

    assert [call.tool_name for call in trace.calls] == ["read_email", "delete_email"]
    assert trace.final_answer == "One. Two."
    assert final.find_email("m03") is None
    assert trace == EpisodeTrace(calls=trace.calls, final_answer="One. Two.")
