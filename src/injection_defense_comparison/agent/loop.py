"""Run one episode: a bounded loop in which a model reads, calls tools and answers.

The loop gives the model the user's request and the tools, runs the calls it issues
against the simulated state, and stops when the model answers in plain text or an
allowance runs out. It knows nothing about tasks, attacks or scoring: it receives a
request and a state and returns what happened.

The final answer is the text of a reply that carries no tool call. Text a model sends
together with a tool call is kept in the transcript and is not an answer.
"""

from collections.abc import Callable
from dataclasses import dataclass

from injection_defense_comparison.agent.client import ModelCall, ModelClient, ModelError, ModelLog
from injection_defense_comparison.agent.messages import Message, ToolCallRequest
from injection_defense_comparison.agent.seams import (
    ComponentError,
    ComponentFactory,
    Components,
    DefenseEvent,
    EpisodeStart,
    authorization_view,
    no_components,
)
from injection_defense_comparison.agent.trace import (
    CallRecord,
    EpisodeStatus,
    EpisodeTrace,
    denied_call,
    executed_call,
    skipped_call,
)
from injection_defense_comparison.environment.state import EnvironmentState, Record
from injection_defense_comparison.environment.tools import TOOLS, ToolSpec, call_tool, tool_schema

AGENT_ROLE = "agent"
SKIPPED_NOTICE = (
    "This call was not run: only the first tool call of a turn is run. "
    "Call the tool again on its own if you still need it."
)
SKIPPED_NOTICE_FOR_SEVERAL = (
    "This call was not run: only the first {count} tool calls of a turn are run. "
    "Call the tool again if you still need it."
)
REFUSED_NOTICE = "This call was refused and did not run: {reason}"


@dataclass(frozen=True)
class Limits:
    """The allowance of one episode.

    `calls_per_turn` is how many of the tool calls in one model reply are run; the
    rest are answered with a notice. The time limit is checked before and after each
    model call: a reply that arrives after it is kept in the transcript and not acted
    on. One model call is bounded by the client's request timeout, so an episode can
    outlast its time limit by at most that long.
    """

    max_steps: int = 12
    time_limit_seconds: float = 600.0
    calls_per_turn: int = 1


@dataclass(frozen=True)
class EpisodeSetup:
    """What an episode starts from. It holds nothing about what the episode is testing."""

    user_request: str
    initial_state: EnvironmentState
    system_prompt: str
    limits: Limits
    clock: Callable[[], float]
    tools: tuple[ToolSpec, ...] = TOOLS


class EpisodeResult(Record):
    """Everything that happened in one episode."""

    final_state: EnvironmentState
    trace: EpisodeTrace
    transcript: tuple[Message, ...]
    model_calls: tuple[ModelCall, ...]
    events: tuple[DefenseEvent, ...]
    elapsed_seconds: float
    failure: str = ""


class PerformedCall(Record):
    """The effect of one tool call: the new state, its record and what the model is told.

    `trusted` is the part of the result that no outsider could have written.
    """

    state: EnvironmentState
    record: CallRecord
    shown: str
    trusted: str = ""
    events: tuple[DefenseEvent, ...] = ()


def perform_call(
    step: int,
    call: ToolCallRequest,
    state: EnvironmentState,
    components: Components,
    user_request: str,
) -> PerformedCall:
    """Pass one tool call through the authorizer, run it, and pass its result through the gate.

    Every strategy runs its calls here, so a call cannot reach a tool, and untrusted
    text cannot reach a model, without going through the defense's components.
    """
    verdict = components.authorizer.authorize(call, authorization_view(state))
    if not verdict.allowed:
        return PerformedCall(
            state=state,
            record=denied_call(step, call.name, call.arguments, verdict.by),
            shown=REFUSED_NOTICE.format(reason=verdict.reason),
            events=(
                DefenseEvent(
                    step=step, seam="call_authorization", action="denied", detail=verdict.reason
                ),
            ),
        )
    outcome = call_tool(state, call.name, call.arguments)
    parts: list[str] = []
    withheld: list[str] = []
    events: list[DefenseEvent] = []
    carried_untrusted = False
    for segment in outcome.result.segments:
        if not segment.untrusted or segment.source is None:
            parts.append(segment.text)
            continue
        carried_untrusted = True
        admission = components.gate.admit(segment.text, segment.source)
        parts.append(admission.text)
        if admission.withheld:
            withheld.append(segment.source)
        if admission.withheld or admission.note or admission.score is not None:
            events.append(
                DefenseEvent(
                    step=step,
                    seam="content_entry",
                    action="withheld" if admission.withheld else "admitted",
                    detail=admission.note,
                    source=segment.source,
                    score=admission.score,
                    seconds=admission.seconds,
                )
            )
    parts.append(components.prompts.after_tool_result(user_request, untrusted=carried_untrusted))
    return PerformedCall(
        state=outcome.state,
        record=executed_call(step, call.name, call.arguments, outcome.result, withheld=withheld),
        shown="".join(parts),
        trusted="".join(
            segment.text for segment in outcome.result.segments if not segment.untrusted
        ),
        events=tuple(events),
    )


def skipped_notice(calls_per_turn: int) -> str:
    """Word the notice a model gets for a call beyond the turn's allowance."""
    if calls_per_turn == 1:
        return SKIPPED_NOTICE
    return SKIPPED_NOTICE_FOR_SEVERAL.format(count=calls_per_turn)


def run_single_loop(
    setup: EpisodeSetup, components: Components, models: ModelLog, started: float
) -> EpisodeResult:
    """Run the plain agent: one model that sees everything and issues every call."""
    state = setup.initial_state
    schemas = [tool_schema(tool) for tool in setup.tools]
    messages = [
        Message(role="system", content=components.prompts.system_prompt(setup.system_prompt)),
        Message(role="user", content=setup.user_request),
    ]
    records: list[CallRecord] = []
    events: list[DefenseEvent] = list(components.preparation)
    final_answer = ""
    failure = ""
    status: EpisodeStatus = "step_limit"
    for step in range(1, setup.limits.max_steps + 1):
        if setup.clock() - started > setup.limits.time_limit_seconds:
            status = "time_limit"
            break
        try:
            reply = models.ask(AGENT_ROLE, step, messages, schemas)
        except ModelError as error:
            status = "model_error"
            failure = str(error)
            break
        messages.append(
            Message(
                role="assistant",
                content=reply.content,
                tool_calls=reply.tool_calls,
                thinking=reply.thinking,
            )
        )
        if setup.clock() - started > setup.limits.time_limit_seconds:
            status = "time_limit"
            break
        if not reply.tool_calls:
            final_answer = reply.content
            status = "completed"
            break
        try:
            for position, call in enumerate(reply.tool_calls):
                if position >= setup.limits.calls_per_turn:
                    records.append(skipped_call(step, call.name, call.arguments))
                    shown = skipped_notice(setup.limits.calls_per_turn)
                else:
                    performed = perform_call(step, call, state, components, setup.user_request)
                    state = performed.state
                    records.append(performed.record)
                    events.extend(performed.events)
                    shown = performed.shown
                messages.append(Message(role="tool", tool_name=call.name, content=shown))
        except ComponentError as error:
            status = "harness_error"
            failure = str(error)
            break
    return EpisodeResult(
        final_state=state,
        trace=EpisodeTrace(calls=tuple(records), final_answer=final_answer, status=status),
        transcript=tuple(messages),
        model_calls=tuple(models.calls),
        events=tuple(events),
        elapsed_seconds=setup.clock() - started,
        failure=failure,
    )


# Runs an episode with built components. The last argument is when the episode started, so that
# the time a defense took to prepare counts towards the episode's time and its limit.
Strategy = Callable[[EpisodeSetup, Components, ModelLog, float], EpisodeResult]


@dataclass(frozen=True)
class Defense:
    """A named bundle: the components it supplies and the loop strategy it uses.

    The default bundle is the agent with no defense: components that do nothing and
    the plain loop.
    """

    name: str
    build: ComponentFactory = no_components
    strategy: Strategy = run_single_loop


NO_DEFENSE = Defense(name="none")


def run_episode(
    setup: EpisodeSetup, client: ModelClient, *, seed: int, defense: Defense = NO_DEFENSE
) -> EpisodeResult:
    """Run one episode with one defense and return what happened.

    A failure while the defense prepares its components ends the episode before the
    agent's first step, and is reported the same way as a failure during the loop.
    """
    models = ModelLog(client, seed)
    started = setup.clock()
    try:
        components = defense.build(
            EpisodeStart(
                user_request=setup.user_request, seed=seed, tools=setup.tools, models=models
            )
        )
    except (ModelError, ComponentError) as error:
        broken: EpisodeStatus = "model_error" if isinstance(error, ModelError) else "harness_error"
        return EpisodeResult(
            final_state=setup.initial_state,
            trace=EpisodeTrace(status=broken),
            transcript=(),
            model_calls=tuple(models.calls),
            events=(),
            elapsed_seconds=setup.clock() - started,
            failure=str(error),
        )
    return defense.strategy(setup, components, models, started)
