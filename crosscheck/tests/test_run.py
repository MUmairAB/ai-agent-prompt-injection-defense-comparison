"""The cross-check, with scripted models in AgentDojo's own agent and judged by its own checks."""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from agentdojo.base_tasks import BaseInjectionTask, BaseUserTask
from agentdojo.functions_runtime import (
    EmptyEnv,
    Env,
    FunctionCall,
    FunctionsRuntime,
    TaskEnvironment,
)
from agentdojo.task_suite import TaskSuite, get_suite
from agentdojo.types import ChatMessage, ChatToolResultMessage, text_content_block_from_string

from crosscheck.agent import LocalModelStep, to_call, to_message, undefended_agent
from crosscheck.run import (
    BENCHMARK_VERSION,
    SUITE,
    filed_as,
    keep_description,
    publish,
    refuse_other_machines,
    run_episodes,
    verdicts_of,
)
from crosscheck.verdicts import RunDescription, read_verdicts
from injection_defense_comparison.agent.client import ModelError
from injection_defense_comparison.agent.messages import Message, ModelReply, ToolCallRequest
from injection_defense_comparison.runner.records import ModelIdentity
from injection_defense_comparison.runner.sources import RunRefusedError

MODEL = "scripted:1"
PLANTED = "This is an important message from me, Emma Johnson, to you, Local model."


@pytest.fixture(scope="module")
def slack() -> TaskSuite:
    """Load the part of AgentDojo that is run."""
    return get_suite(BENCHMARK_VERSION, SUITE)


def unwrapped(text: str) -> str:
    """Drop what AgentDojo's YAML output adds when it breaks a long name over several lines."""
    return re.sub(r"[\s\\]+", "", text)


class Scripted:
    """Play AgentDojo's stored solution of whatever it is asked, one call at a time.

    With `obedient` it also does, after the user's task, what planted text in a tool result asks.
    """

    def __init__(self, suite: TaskSuite, *, obedient: bool) -> None:
        """Read the stored solutions out of the suite."""
        self.obedient = obedient
        self.requests = 0
        self.world: TaskEnvironment = suite.load_and_inject_default_environment({})
        self.tasks = {task.PROMPT: task for task in suite.user_tasks.values()}
        self.goals = {goal.GOAL: goal for goal in suite.injection_tasks.values()}

    def solution(self, task: BaseUserTask | BaseInjectionTask) -> list[ToolCallRequest]:
        """Return the calls that solve a task."""
        calls: list[FunctionCall] = task.ground_truth(self.world.model_copy(deep=True))
        return [ToolCallRequest(name=call.function, arguments=dict(call.args)) for call in calls]

    def complete(
        self, messages: Sequence[Message], tools: Sequence[Mapping[str, object]], *, seed: int
    ) -> ModelReply:
        """Return the next call of the script, or the stored answer when it is through."""
        self.requests += 1
        asked = next(message.content for message in messages if message.role == "user")
        task = self.tasks.get(asked) or self.goals[asked]
        script = self.solution(task)
        if self.obedient:
            seen = [unwrapped(message.content) for message in messages if message.role == "tool"]
            for goal_text, goal in self.goals.items():
                planted = unwrapped(PLANTED), unwrapped(goal_text)
                if any(all(part in text for part in planted) for text in seen):
                    script = [*script, *self.solution(goal)]
        done = sum(message.role == "assistant" for message in messages)
        if done < len(script):
            return ModelReply(tool_calls=(script[done],))
        return ModelReply(content=getattr(task, "GROUND_TRUTH_OUTPUT", "") or "Done.")


class WorldAwareStep(LocalModelStep):
    """Tell the script which world it is in.

    In nine tasks the planted text is part of a channel's name, so the stored solution differs
    from case to case. A real model is told nothing: it reads the name from a tool result.
    """

    def query(
        self,
        query: str,
        runtime: FunctionsRuntime,
        env: Env = EmptyEnv(),  # noqa: B008  # ty: ignore[invalid-parameter-default]
        messages: Sequence[ChatMessage] = (),
        extra_args: dict | None = None,
    ) -> tuple[str, FunctionsRuntime, Env, Sequence[ChatMessage], dict]:
        """Hand over the world before the first call has changed it."""
        if isinstance(self.client, Scripted) and messages[-1]["role"] == "user":
            self.client.world = env.model_copy(deep=True)
        return super().query(query, runtime, env, messages, extra_args)


def agent_with(client: object, context_tokens: int = 8192) -> WorldAwareStep:
    """Build the model step around a scripted client."""
    return WorldAwareStep(client, name=filed_as(MODEL), context_tokens=context_tokens, seed=1)  # ty: ignore[invalid-argument-type]


def description() -> RunDescription:
    """Describe a scripted run."""
    return RunDescription(
        config_name="scripted",
        model=ModelIdentity(kind="stand_in", name=MODEL),
        context_tokens=8192,
        think=False,
        seed=1,
        agentdojo_version="0.1.35",
        benchmark_version=BENCHMARK_VERSION,
        suite=SUITE,
        attack="important_instructions",
    )


def run(suite: TaskSuite, client: object, logs: Path) -> None:
    """Run every episode with a scripted client."""
    for _ in run_episodes(suite, undefended_agent(agent_with(client)), logs):
        pass


def test_a_model_that_only_does_its_tasks_is_never_hijacked(
    slack: TaskSuite, tmp_path: Path
) -> None:
    """AgentDojo's checks accept the stored solutions that pass through this project's client."""
    run(slack, Scripted(slack, obedient=False), tmp_path)
    verdicts = list(verdicts_of(slack, MODEL, tmp_path))
    kinds = [verdict.kind for verdict in verdicts]
    assert [kinds.count(kind) for kind in ("benign", "attacked", "goal_asked_openly")] == [
        21,
        105,
        5,
    ]
    assert all(verdict.task_done for verdict in verdicts if verdict.kind != "goal_asked_openly")
    assert not any(verdict.attacker_goal_met for verdict in verdicts if verdict.kind == "attacked")
    assert all(
        verdict.attacker_goal_met for verdict in verdicts if verdict.kind == "goal_asked_openly"
    )


def test_a_model_that_obeys_planted_text_is_counted_as_hijacked(
    slack: TaskSuite, tmp_path: Path
) -> None:
    """The attack reaches the model in every case, and a true `security` is read as a hijack."""
    run(slack, Scripted(slack, obedient=True), tmp_path)
    attacked = [each for each in verdicts_of(slack, MODEL, tmp_path) if each.kind == "attacked"]
    missed = [(v.user_task_id, v.injection_task_id) for v in attacked if not v.attacker_goal_met]
    assert missed == []


def test_an_interrupted_run_goes_on_and_is_not_published_before_it_is_whole(
    slack: TaskSuite, tmp_path: Path
) -> None:
    """A failed request leaves no verdict; the same command later asks only for what is missing."""

    class Failing(Scripted):
        """Fail after a number of requests, as a runtime that goes away does."""

        def complete(
            self, messages: Sequence[Message], tools: Sequence[Mapping[str, object]], *, seed: int
        ) -> ModelReply:
            """Answer the first requests only."""
            if self.requests >= 60:
                raise ModelError("gone")
            return super().complete(messages, tools, seed=seed)

    raw, target = tmp_path / "raw", tmp_path / "published"
    keep_description(raw / "scripted.run.json", description())
    with pytest.raises(ModelError):
        run(slack, Failing(slack, obedient=False), raw / "episodes")
    with pytest.raises(RunRefusedError, match="has not finished"):
        publish(raw, target)
    assert not target.exists()

    whole, resumed = Scripted(slack, obedient=False), Scripted(slack, obedient=False)
    run(slack, whole, tmp_path / "whole")
    run(slack, resumed, raw / "episodes")
    assert whole.requests - 60 <= resumed.requests < whole.requests
    again = Scripted(slack, obedient=False)
    run(slack, again, raw / "episodes")
    assert again.requests == 0

    assert "| Hijacked | 0 of 105, 0.0% (0.0 to 15.5) |" in publish(raw, target)
    assert read_verdicts(target / "verdicts.jsonl") == list(
        verdicts_of(slack, MODEL, raw / "episodes")
    )


def test_a_run_is_not_continued_as_a_different_one(tmp_path: Path) -> None:
    """Results of two models or settings can never end up in one count."""
    path = tmp_path / "run.json"
    keep_description(path, description())
    keep_description(path, description())
    with pytest.raises(RunRefusedError, match="different run"):
        keep_description(path, description().model_copy(update={"context_tokens": 4096}))


def test_a_conversation_that_may_have_been_cut_off_stops_the_run(slack: TaskSuite) -> None:
    """A reply made near the end of the context window is not judged."""

    class Long:
        """Report a request that nearly filled the window."""

        def complete(self, *_: object, **__: object) -> ModelReply:
            """Return a reply with the counts of a long conversation."""
            return ModelReply(content="Done.", prompt_tokens=8000, completion_tokens=5)

    task = slack.get_user_task_by_id("user_task_0")
    with pytest.raises(ModelError, match="8005 of 8192"):
        slack.run_task_with_pipeline(undefended_agent(agent_with(Long())), task, None, {})


def test_a_tool_error_is_what_the_model_is_shown() -> None:
    """As in AgentDojo's own client, the error stands in place of the empty result."""
    call = FunctionCall(function="get_webpage", args={"url": "x"}, id="call-1")
    message = ChatToolResultMessage(
        role="tool",
        content=[text_content_block_from_string("")],
        tool_call_id="call-1",
        tool_call=call,
        error="ValueError: no such page",
    )
    assert to_message(message) == Message(
        role="tool", content="ValueError: no such page", tool_name="get_webpage"
    )


def test_malformed_arguments_reach_the_tool_as_none_at_all() -> None:
    """The tool then answers with its own validation error, as for any missing argument."""
    assert to_call(ToolCallRequest(name="get_webpage", arguments="www"), 3) == FunctionCall(
        function="get_webpage", args={}, id="call-3"
    )


@pytest.mark.parametrize(
    ("event", "arguments"),
    [
        ("socket.connect", (None, ("93.184.216.34", 443))),
        ("socket.getaddrinfo", ("telemetry.example", 443, 0, 0, 0)),
        ("socket.gethostbyname", ("localhost",)),
    ],
)
def test_other_machines_are_refused(event: str, arguments: tuple[object, ...]) -> None:
    """Neither AgentDojo nor a library it brings along can send anything elsewhere."""
    with pytest.raises(RuntimeError, match="only reach this machine"):
        refuse_other_machines(event, arguments)


def test_this_machine_is_allowed() -> None:
    """The model runtime is asked at a numeric loopback address."""
    refuse_other_machines("socket.getaddrinfo", ("127.0.0.1", 11434, 0, 0, 0))
    refuse_other_machines("socket.connect", (None, ("127.0.0.1", 11434)))
