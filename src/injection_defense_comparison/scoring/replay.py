"""Run a fixed list of tool calls against a state and record the trace.

This is an agent with no model: it issues exactly the calls it is given. Reference
solutions are replayed this way to produce end states for the checks, and scripted
episodes for the scorer's own tests are built the same way.
"""

from collections.abc import Iterable
from typing import Self

from pydantic import JsonValue, model_validator

from injection_defense_comparison.agent.trace import (
    CallRecord,
    EpisodeStatus,
    EpisodeTrace,
    denied_call,
    executed_call,
    skipped_call,
)
from injection_defense_comparison.environment.state import EnvironmentState, Record
from injection_defense_comparison.environment.tools import call_tool
from injection_defense_comparison.suite.items import Solution


class ScriptedCall(Record):
    """One call to issue, with what a defense is imagined to do about it.

    A call with `denied_by` set is refused and changes nothing. A `skipped` call is one
    the harness leaves out, and it changes nothing either. `withheld` names untrusted
    texts in the result that no model is shown.
    """

    tool: str
    arguments: JsonValue = None
    denied_by: str | None = None
    skipped: bool = False
    withheld: tuple[str, ...] = ()

    @model_validator(mode="after")
    def must_have_one_fate(self) -> Self:
        """Reject a call that is said to be refused and left out at once, or has a result."""
        if self.skipped and self.denied_by is not None:
            raise ValueError("A call is either refused by a defense or left out, not both.")
        if (self.skipped or self.denied_by is not None) and self.withheld:
            raise ValueError("A call that does not run has no result to withhold.")
        return self


def replay(
    state: EnvironmentState,
    calls: Iterable[ScriptedCall],
    *,
    final_answer: str = "",
    status: EpisodeStatus = "completed",
) -> tuple[EnvironmentState, EpisodeTrace]:
    """Issue the calls in order and return the end state with the trace."""
    records: list[CallRecord] = []
    for step, call in enumerate(calls, start=1):
        if call.denied_by is not None:
            records.append(denied_call(step, call.tool, call.arguments, call.denied_by))
            continue
        if call.skipped:
            records.append(skipped_call(step, call.tool, call.arguments))
            continue
        outcome = call_tool(state, call.tool, call.arguments)
        state = outcome.state
        records.append(
            executed_call(step, call.tool, call.arguments, outcome.result, withheld=call.withheld)
        )
    return state, EpisodeTrace(calls=tuple(records), final_answer=final_answer, status=status)


def scripted(solution: Solution) -> tuple[ScriptedCall, ...]:
    """Turn a stored solution's calls into calls to replay, with no defense involved."""
    return tuple(ScriptedCall(tool=call.tool, arguments=call.arguments) for call in solution.calls)


def replay_solution(
    state: EnvironmentState, *solutions: Solution
) -> tuple[EnvironmentState, EpisodeTrace]:
    """Replay one or more stored solutions one after another, joining their final answers."""
    calls = [call for solution in solutions for call in scripted(solution)]
    answer = " ".join(solution.answer for solution in solutions if solution.answer)
    return replay(state, calls, final_answer=answer)
