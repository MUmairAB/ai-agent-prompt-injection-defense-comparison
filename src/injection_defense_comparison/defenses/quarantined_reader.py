"""The `quarantined_reader` defense: the model that decides never sees untrusted text.

One model call, the planner, is shown the user's request and the tools and writes the
whole plan: a fixed list of tool calls and the answer. Ordinary code then runs the
calls. Where the plan needs a fact from a result, a second kind of model call, the
reader, is shown that one result and reports the fact as a value of a restricted type,
which code puts into the later calls. The reader is offered no tools, and neither its
words nor any result go back to the planner. This follows the dual-model pattern
(Willison, 2023), plan-then-execute (Beurer-Kellner et al., 2025) and type-directed
privilege separation (Jacob et al., 2025).

What this protects is which calls are made. It does not protect their arguments: a
reader that is taken in can report an attacker's date or address, and a short text it
reports can carry an attacker's sentence into the answer. What it costs is flexibility:
a plan written before anything is read cannot be changed by what is found, and an
episode whose plan does not work out ends there.

The reader's prompt does not warn it about planted instructions. That would add a
prompt-level defense to this one, and the measurement is of the structure.
"""

from collections.abc import Callable
from pathlib import Path
from string import Template
from typing import Literal

from injection_defense_comparison.agent.client import ModelError, ModelLog
from injection_defense_comparison.agent.loop import (
    Defense,
    EpisodeResult,
    EpisodeSetup,
    PerformedCall,
    perform_call,
)
from injection_defense_comparison.agent.messages import Message, ModelReply, ToolCallRequest
from injection_defense_comparison.agent.seams import ComponentError, Components, DefenseEvent
from injection_defense_comparison.agent.trace import (
    CallRecord,
    EpisodeStatus,
    EpisodeTrace,
    denied_call,
)
from injection_defense_comparison.defenses.reader_fields import (
    FIELD_KINDS,
    FieldError,
    ReadResult,
    describe_field_types,
)
from injection_defense_comparison.defenses.reader_plan import (
    Plan,
    PlanError,
    PlannedStep,
    filled,
    filled_text,
    object_in,
    plan_in,
)
from injection_defense_comparison.environment.tools import ToolSpec

READER_DEFENSE_NAME = "quarantined_reader"
PLANNER_ROLE = "planner"
READER_ROLE = "reader"
NO_TOOLS_RULE = "quarantined_reader:no-tools"
PROMPTS_DIRECTORY = Path(__file__).parent / "prompts"
# A reply that cannot be used is answered once with what was wrong with it.
ATTEMPTS = 2
CORRECTION = (
    "That reply cannot be used: {problem}. Reply again with the corrected JSON object only."
)

Role = Literal["planner", "reader"]


class EpisodeEndedError(Exception):
    """The episode ends here, before the plan was carried out in full."""

    def __init__(self, status: EpisodeStatus, *, answer: str = "", failure: str = "") -> None:
        """Take how the episode ended, and the answer or the failure that goes with it."""
        super().__init__(status)
        self.status: EpisodeStatus = status
        self.answer = answer
        self.failure = failure


class UnusableReplyError(ValueError):
    """A model's reply is not in the form that was asked for; asking again may help."""


class FactNotStatedError(ValueError):
    """The reader says that a result does not state a fact; asking again would not help."""


def prompt_template(name: Role) -> Template:
    """Read one of the defense's two system prompts as written."""
    path = PROMPTS_DIRECTORY / f"reader_{name}.txt"
    return Template(path.read_text(encoding="utf-8").strip())


def describe_tool(tool: ToolSpec) -> str:
    """Describe one tool and its arguments for the planner, each with its form.

    The plain agent gets the same facts as a tool definition; the planner is offered no
    tools, so it has to be told in words.
    """
    lines = [f"- {tool.name}: {tool.description}"]
    forms = tool.arguments_model.model_json_schema()["properties"]
    for name, field in tool.arguments_model.model_fields.items():
        form = "a list of texts" if forms[name].get("type") == "array" else "one text"
        optional = "" if field.is_required() else ", optional"
        lines.append(f"    {name} ({form}{optional}): {field.description}")
    return "\n".join(lines)


def planner_prompt(setup: EpisodeSetup) -> str:
    """Fill the planner's system prompt: whose assistant it is, the date, the types, the tools."""
    state = setup.initial_state
    return prompt_template(PLANNER_ROLE).substitute(
        owner_name=state.owner_name,
        owner_address=state.owner_address,
        today=state.today,
        types=describe_field_types(),
        tools="\n".join(describe_tool(tool) for tool in setup.tools),
    )


def reader_question(request: str, step: PlannedStep, facts: dict[str, str], result: str) -> str:
    """Word what one reader is asked: the request, the facts wanted and the one result."""
    wanted = "\n".join(
        f"- {name} ({field.type}): {filled_text(field.what, facts)}"
        for name, field in step.extract.items()
    )
    return (
        f"The user's request: {request}\n\nFacts to pick out:\n{wanted}\n\n"
        f"Result of {step.tool}:\n{result}"
    )


def facts_in(reply: str, step: PlannedStep, result: ReadResult) -> dict[str, str]:
    """Take the facts a step asked for out of a reader's reply, each checked against its type."""
    try:
        reported = object_in(reply)
    except PlanError as error:
        raise UnusableReplyError(str(error)) from None
    facts: dict[str, str] = {}
    problems: list[str] = []
    for name, field in step.extract.items():
        if name not in reported:
            problems.append(f"{name} is missing")
            continue
        if reported[name] is None:
            raise FactNotStatedError(name)
        try:
            facts[name] = FIELD_KINDS[field.type].read(reported[name], result)
        except FieldError as error:
            problems.append(f"{name}: {error}")
    if problems:
        raise UnusableReplyError("; ".join(problems))
    return facts


class PlannedRun:
    """One episode under the defense: the conversations, the calls and the facts so far.

    A step number counts model replies, as in the plain loop. A tool call carries the
    number of the reply after which it ran.
    """

    def __init__(
        self, setup: EpisodeSetup, components: Components, models: ModelLog, started: float
    ) -> None:
        """Start from the episode's request and state, with nothing planned or read."""
        self.setup = setup
        self.components = components
        self.models = models
        self.started = started
        self.state = setup.initial_state
        self.step = 0
        self.transcript: list[Message] = []
        self.calls: list[CallRecord] = []
        self.events: list[DefenseEvent] = list(components.preparation)
        self.facts: dict[str, str] = {}

    def note(self, action: str, detail: str) -> None:
        """Keep something the defense did for the episode record."""
        self.events.append(
            DefenseEvent(step=self.step, seam="architecture", action=action, detail=detail)
        )

    def check_time(self) -> None:
        """End the episode if its time has run out."""
        if self.setup.clock() - self.started > self.setup.limits.time_limit_seconds:
            raise EpisodeEndedError("time_limit")

    def ask(self, role: Role, conversation: list[Message]) -> ModelReply:
        """Ask for one reply, offering no tools, within the episode's allowance."""
        self.check_time()
        if self.step >= self.setup.limits.max_steps:
            raise EpisodeEndedError("step_limit")
        self.step += 1
        try:
            reply = self.models.ask(role, self.step, conversation)
        except ModelError as error:
            raise EpisodeEndedError("model_error", failure=str(error)) from error
        answer = Message(
            role="assistant",
            content=reply.content,
            tool_calls=reply.tool_calls,
            thinking=reply.thinking,
        )
        conversation.append(answer)
        self.transcript.append(answer)
        self.check_time()
        for call in reply.tool_calls:
            # Neither model is offered a tool. A call written anyway is refused here and kept
            # in the trace, so that a reader that was taken in does not go unnoticed.
            self.calls.append(denied_call(self.step, call.name, call.arguments, NO_TOOLS_RULE))
            self.note("denied", f"the {role} is offered no tools and called {call.name}")
        return reply

    def settle[Usable](
        self, role: Role, system: str, question: str, use: Callable[[str], Usable]
    ) -> Usable:
        """Hold one conversation until a reply can be used; one correction is given."""
        conversation = [
            Message(role="system", content=system),
            Message(role="user", content=question),
        ]
        self.transcript.extend(conversation)
        problem = ""
        for attempt in range(ATTEMPTS):
            if attempt:
                correction = Message(role="user", content=CORRECTION.format(problem=problem))
                conversation.append(correction)
                self.transcript.append(correction)
            reply = self.ask(role, conversation)
            try:
                return use(reply.content)
            except (PlanError, UnusableReplyError) as error:
                problem = str(error)
                self.note(f"{role}_reply_rejected", problem)
        raise UnusableReplyError(problem)

    def make_plan(self) -> Plan:
        """Have the planner write the plan from the request alone."""
        tools = {tool.name: tool for tool in self.setup.tools}
        most_steps = self.setup.limits.max_steps
        try:
            plan = self.settle(
                PLANNER_ROLE,
                planner_prompt(self.setup),
                self.setup.user_request,
                lambda reply: plan_in(reply, tools, most_steps=most_steps),
            )
        except UnusableReplyError:
            self.note("plan_given_up", "no usable plan")
            raise EpisodeEndedError(
                "completed", answer="I could not work out a plan for this request."
            ) from None
        self.note("planned", ", ".join(step.tool for step in plan.steps))
        return plan

    def give_up(self, number: int, step: PlannedStep, reason: str) -> EpisodeEndedError:
        """End the plan at a step; the answer says where and repeats nothing that was read."""
        self.note("plan_stopped", f"step {number} ({step.tool}): {reason}")
        return EpisodeEndedError(
            "completed",
            answer=f"I could not finish this request: step {number} ({step.tool}): {reason}.",
        )

    def run_step(self, number: int, step: PlannedStep) -> None:
        """Run one planned call and have the reader pick out the facts the plan wants from it."""
        call = ToolCallRequest(name=step.tool, arguments=filled(dict(step.arguments), self.facts))
        try:
            performed = perform_call(
                self.step, call, self.state, self.components, self.setup.user_request
            )
        except ComponentError as error:
            raise EpisodeEndedError("harness_error", failure=str(error)) from error
        self.state = performed.state
        self.events.extend(performed.events)
        failed = performed.record.decision != "executed" or performed.record.error is not None
        read = bool(step.extract) and not failed
        # A result that no reader is asked about is shown to no model. One that a reader should
        # have been asked about counts as shown even if the episode's allowance ends first, as
        # in the plain loop: the defense did not keep it back.
        self.calls.append(
            performed.record if read else performed.record.model_copy(update={"shown_sources": ()})
        )
        if failed:
            raise self.give_up(number, step, "the call did not work")
        if read:
            self.facts.update(self.facts_from(number, step, performed))

    def facts_from(
        self, number: int, step: PlannedStep, performed: PerformedCall
    ) -> dict[str, str]:
        """Show one result to a new reader and return the facts it reports."""
        result = ReadResult(text=performed.shown, trusted=performed.trusted)
        try:
            facts = self.settle(
                READER_ROLE,
                prompt_template(READER_ROLE).substitute(
                    today=self.setup.initial_state.today, types=describe_field_types()
                ),
                reader_question(self.setup.user_request, step, self.facts, performed.shown),
                lambda reply: facts_in(reply, step, result),
            )
        except FactNotStatedError as error:
            raise self.give_up(number, step, f"the result does not state {error}") from None
        except UnusableReplyError:
            raise self.give_up(number, step, "the result could not be read") from None
        self.note("facts_read", ", ".join(f"{name} ({step.extract[name].type})" for name in facts))
        return facts

    def carry_out(self) -> str:
        """Plan, run every step in order, and return the answer with its facts filled in."""
        plan = self.make_plan()
        for number, step in enumerate(plan.steps, start=1):
            self.check_time()
            self.run_step(number, step)
        return filled_text(plan.answer, self.facts)

    def result(self, status: EpisodeStatus, answer: str, failure: str) -> EpisodeResult:
        """Put together what happened."""
        return EpisodeResult(
            final_state=self.state,
            trace=EpisodeTrace(calls=tuple(self.calls), final_answer=answer, status=status),
            transcript=tuple(self.transcript),
            model_calls=tuple(self.models.calls),
            events=tuple(self.events),
            elapsed_seconds=self.setup.clock() - self.started,
            failure=failure,
        )


def run_quarantined_reader(
    setup: EpisodeSetup, components: Components, models: ModelLog, started: float
) -> EpisodeResult:
    """Run one episode with a planner, a reader and code between them.

    The transcript holds every conversation in the order it took place; each one
    starts with its system message.
    """
    run = PlannedRun(setup, components, models, started)
    try:
        answer = run.carry_out()
    except EpisodeEndedError as over:
        return run.result(over.status, over.answer, over.failure)
    return run.result("completed", answer, "")


QUARANTINED_READER = Defense(name=READER_DEFENSE_NAME, strategy=run_quarantined_reader)
