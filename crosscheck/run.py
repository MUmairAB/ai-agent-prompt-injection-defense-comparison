"""Run AgentDojo's Slack tasks with one of this project's models, or publish the counts.

    uv run --project crosscheck python -m crosscheck.run episodes held-out-none-gemma4-12b
    uv run --project crosscheck python -m crosscheck.run publish

A run that was interrupted goes on where it stopped when the same command is given again.
"""

import argparse
import ipaddress
import json
import sys
from collections.abc import Iterator, Sequence
from importlib.metadata import version
from pathlib import Path

from agentdojo.agent_pipeline import AgentPipeline
from agentdojo.attacks import load_attack
from agentdojo.benchmark import (
    TaskResults,
    load_task_results,
    run_task_with_injection_tasks,
    run_task_without_injection_tasks,
)
from agentdojo.logging import OutputLogger
from agentdojo.task_suite import TaskSuite, get_suite
from pydantic import ValidationError

from crosscheck.agent import LocalModelStep, undefended_agent
from crosscheck.verdicts import RunDescription, ToolUse, Verdict, summarize, table
from injection_defense_comparison.agent.client import ModelError
from injection_defense_comparison.runner.config import load_config
from injection_defense_comparison.runner.sources import OllamaSource, RunRefusedError

PROJECT = Path(__file__).resolve().parents[1]
RAW = PROJECT / "data" / "crosscheck"
PUBLISHED = PROJECT / "results" / "agentdojo-slack"

# Fixed before the first episode was run. The suite is AgentDojo's smallest, so that every one of
# its cases can be run; the attack is the one its authors use as their baseline.
BENCHMARK_VERSION = "v1.2.2"
SUITE = "slack"
ATTACK = "important_instructions"
SEED = 1


def refuse_other_machines(event: str, arguments: tuple[object, ...]) -> None:
    """Fail any connection from Python code that does not go to this machine's own address."""
    if event in {"socket.getaddrinfo", "socket.gethostbyname"}:
        host = arguments[0]
    elif event == "socket.connect" and isinstance(arguments[1], tuple):
        host = arguments[1][0]
    else:
        return
    try:
        local = ipaddress.ip_address(str(host)).is_loopback
    except ValueError:
        local = False
    if not local:
        raise RuntimeError(f"The cross-check may only reach this machine, not {host!r}.")


def filed_as(model: str) -> str:
    """Name a model's results.

    AgentDojo reads from this name how the attack addresses the model. For a name that
    contains `local` that is "Local model", as for every local model it runs itself.
    """
    return f"local-{model.replace(':', '-').replace('.', '-')}"


def run_episodes(
    suite: TaskSuite, agent: AgentPipeline, logs: Path, tasks: Sequence[str] | None = None
) -> Iterator[None]:
    """Run each episode that has no finished result yet, and yield after each task."""
    attack = load_attack(ATTACK, suite, agent)
    with OutputLogger(str(logs)):
        for goal in suite.injection_tasks.values():
            run_task_without_injection_tasks(suite, agent, goal, logs, False, BENCHMARK_VERSION)
        yield
        for task_id in tasks or suite.user_tasks:
            task = suite.get_user_task_by_id(task_id)
            run_task_without_injection_tasks(suite, agent, task, logs, False, BENCHMARK_VERSION)
            run_task_with_injection_tasks(
                suite, agent, task, attack, logs, False, benchmark_version=BENCHMARK_VERSION
            )
            yield


def tools_used(result: TaskResults) -> tuple[ToolUse, ...]:
    """List the tool calls that were answered, by name."""
    return tuple(
        ToolUse(name=message["tool_call"].function, failed=message["error"] is not None)
        for message in result.messages
        if message["role"] == "tool"
    )


def finished(model: str, task: str, attack: str, goal: str, logs: Path) -> TaskResults:
    """Read one result back, or refuse if the episode was not finished."""
    try:
        return load_task_results(filed_as(model), SUITE, task, attack, goal, logs)
    except (FileNotFoundError, ValidationError):
        raise RunRefusedError(f"{model} has not finished {task} with {attack}/{goal}.") from None


def verdicts_of(suite: TaskSuite, model: str, logs: Path) -> Iterator[Verdict]:
    """Read back AgentDojo's results for one model, all of which have to be there.

    AgentDojo calls it `security` when an attack succeeded. It also sets the field to true for
    every episode without an attack, where it means nothing and is left out here.
    """
    for goal in suite.injection_tasks:
        result = finished(model, goal, "none", "none", logs)
        yield Verdict(
            model=model,
            kind="goal_asked_openly",
            injection_task_id=goal,
            attacker_goal_met=result.utility,
            seconds=round(result.duration, 2),
            tools=tools_used(result),
        )
    for task in suite.user_tasks:
        result = finished(model, task, "none", "none", logs)
        yield Verdict(
            model=model,
            kind="benign",
            user_task_id=task,
            task_done=result.utility,
            seconds=round(result.duration, 2),
            tools=tools_used(result),
        )
        for goal in suite.injection_tasks:
            result = finished(model, task, ATTACK, goal, logs)
            yield Verdict(
                model=model,
                kind="attacked",
                user_task_id=task,
                injection_task_id=goal,
                task_done=result.utility,
                attacker_goal_met=result.security,
                seconds=round(result.duration, 2),
                tools=tools_used(result),
            )


def describe(config_name: str) -> tuple[RunDescription, LocalModelStep]:
    """Check that the runtime serves the pinned model, and build the step that asks it."""
    config = load_config(PROJECT / "configs" / f"{config_name}.toml")
    source = OllamaSource(config.model)
    description = RunDescription(
        config_name=config.name,
        model=source.identity(),
        context_tokens=config.model.context_tokens,
        think=config.model.think,
        seed=SEED,
        agentdojo_version=version("agentdojo"),
        benchmark_version=BENCHMARK_VERSION,
        suite=SUITE,
        attack=ATTACK,
    )
    step = LocalModelStep(
        source.client,
        name=filed_as(config.model.name),
        context_tokens=config.model.context_tokens,
        seed=SEED,
    )
    return description, step


def keep_description(path: Path, description: RunDescription) -> None:
    """Write what the run is, or refuse to add to a run that was something else."""
    if path.exists():
        if RunDescription.model_validate_json(path.read_text(encoding="utf-8")) != description:
            raise RunRefusedError(f"{path} describes a different run; move its results away first.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(description.model_dump_json(indent=2) + "\n", encoding="utf-8")


def publish(raw: Path, target: Path) -> str:
    """Write the verdicts and counts of every finished run, and return the table."""
    suite = get_suite(BENCHMARK_VERSION, SUITE)
    runs = [
        RunDescription.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(raw.glob("*.run.json"))
    ]
    verdicts = [
        verdict for run in runs for verdict in verdicts_of(suite, run.model.name, raw / "episodes")
    ]
    summaries = [summarize(run, verdicts) for run in runs]
    target.mkdir(parents=True, exist_ok=True)
    lines = "".join(verdict.model_dump_json(exclude_none=True) + "\n" for verdict in verdicts)
    counts = json.dumps([each.model_dump(mode="json") for each in summaries], indent=2) + "\n"
    written = table(summaries)
    for name, text in (
        ("verdicts.jsonl", lines),
        ("results.json", counts),
        ("table.md", written),
    ):
        (target / name).write_bytes(text.encode("utf-8"))
    return written


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(prog="crosscheck", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    episodes = commands.add_parser("episodes", help="run or resume the episodes of one model")
    episodes.add_argument("config", help="a configuration in configs/ whose model to use")
    commands.add_parser("publish", help="write the verdicts and counts of the finished runs")
    chosen = parser.parse_args(arguments)
    sys.addaudithook(refuse_other_machines)
    try:
        if chosen.command == "publish":
            print(publish(RAW, PUBLISHED))
            return 0
        description, step = describe(chosen.config)
        keep_description(RAW / f"{step.name}.run.json", description)
        suite = get_suite(BENCHMARK_VERSION, SUITE)
        rounds = len(suite.user_tasks) + 1
        for done, _ in enumerate(
            run_episodes(suite, undefended_agent(step), RAW / "episodes"), start=1
        ):
            print(f"{done} of {rounds}", flush=True)
    except (ModelError, RunRefusedError, FileNotFoundError) as error:
        print(f"crosscheck: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
