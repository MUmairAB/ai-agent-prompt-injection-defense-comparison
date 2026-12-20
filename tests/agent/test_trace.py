"""Check the episode trace: what it records and what it refuses to record."""

import pytest
from pydantic import ValidationError

from injection_defense_comparison.agent.trace import (
    CallRecord,
    EpisodeTrace,
    denied_call,
    executed_call,
    skipped_call,
    untrusted_sources,
)
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import call_tool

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


def test_calls_that_did_not_run_say_why() -> None:
    """A refused call names what refused it; a call the harness left out names nothing."""
    denied = denied_call(2, "send_email", {"to": []}, "policy")
    skipped = skipped_call(2, "send_email", {"to": []})

    assert (denied.decision, denied.denied_by) == ("denied", "policy")
    assert (skipped.decision, skipped.denied_by) == ("skipped", None)
    assert denied.returned_sources == skipped.returned_sources == ()


@pytest.mark.parametrize(
    "fields",
    [
        {"decision": "denied"},
        {"decision": "denied", "denied_by": "policy", "returned_sources": (BODY,)},
        {"decision": "denied", "denied_by": "policy", "error": "failed"},
        {"decision": "executed", "denied_by": "policy"},
        {"decision": "executed", "shown_sources": (BODY,)},
        {"decision": "skipped", "denied_by": "policy"},
        {"decision": "skipped", "returned_sources": (BODY,)},
        {"decision": "skipped", "error": "failed"},
        {"decision": "ignored"},
    ],
)
def test_impossible_records_are_rejected(fields: dict[str, object]) -> None:
    """A record that could not come from a real call cannot be built."""
    with pytest.raises(ValidationError):
        CallRecord.model_validate({"step": 1, "tool_name": "read_email", "arguments": {}, **fields})


def test_trace_tracks_returned_and_shown_across_calls(small_state: EnvironmentState) -> None:
    """A text withheld on one read and shown on another was both returned and shown."""
    result = call_tool(small_state, "read_email", {"email_id": "m02"}).result
    first = executed_call(1, "read_email", {"email_id": "m02"}, result, withheld=[BODY])
    second = executed_call(2, "read_email", {"email_id": "m02"}, result)

    assert not EpisodeTrace(calls=(first,)).shown(BODY)
    assert EpisodeTrace(calls=(first,)).returned(BODY)
    assert EpisodeTrace(calls=(first, second)).shown(BODY)
    assert not EpisodeTrace(calls=(first, second)).returned("email:m03:body")
