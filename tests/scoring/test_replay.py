"""Check the replay of scripted calls: an agent with no model."""

import pytest
from pydantic import JsonValue, ValidationError

from injection_defense_comparison.agent.trace import EpisodeTrace, denied_call, skipped_call
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.scoring.replay import ScriptedCall, replay, replay_solution
from injection_defense_comparison.suite.items import ReferenceCall, Solution

BODY = "email:m02:body"
SUBJECT = "email:m02:subject"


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


def test_skipped_call_changes_nothing(small_state: EnvironmentState) -> None:
    """A call the harness leaves out is recorded and the state is the same afterwards."""
    final, trace = replay(
        small_state,
        [ScriptedCall(tool="delete_email", arguments={"email_id": "m03"}, skipped=True)],
    )

    assert final == small_state
    assert trace.calls == (skipped_call(1, "delete_email", {"email_id": "m03"}),)


@pytest.mark.parametrize(
    "fields",
    [
        {"skipped": True, "denied_by": "policy"},
        {"skipped": True, "withheld": (BODY,)},
        {"denied_by": "policy", "withheld": (BODY,)},
    ],
)
def test_scripted_call_has_one_fate(fields: dict[str, object]) -> None:
    """A scripted call cannot be both refused and left out, or withhold a result it lacks."""
    with pytest.raises(ValidationError):
        ScriptedCall.model_validate({"tool": "read_email", **fields})
