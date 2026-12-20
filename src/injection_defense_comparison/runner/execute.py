"""Run a configuration's episodes, one record each, so that a stopped run can go on.

A run appends one line per finished episode and never rewrites a finished line. When
it starts it reads what is already there and runs only what is missing, so stopping
it at any moment loses at most the episode in flight, and starting it again neither
repeats nor skips one.

An episode that fails because the model's reply was unusable is an outcome and is
recorded. An episode that fails because the runtime has stopped answering is not the
model's doing: it is left unrecorded, the run stops, and the next start runs it again.
"""

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from injection_defense_comparison import __version__
from injection_defense_comparison.agent.loop import EpisodeSetup, run_episode
from injection_defense_comparison.agent.prompting import base_system_prompt, system_prompt_hash
from injection_defense_comparison.agent.trace import FAILED_STATUSES
from injection_defense_comparison.attacks.render import attacked_world
from injection_defense_comparison.defenses.registry import defense_named
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.provenance import (
    code_revision,
    source_fingerprint,
    suite_hash,
)
from injection_defense_comparison.runner.records import (
    Conditions,
    EpisodeRecord,
    ModelIdentity,
    PlannedEpisode,
    RecordFileError,
    append_record,
    came_near_context_limit,
    drop_unfinished_line,
    planned_episodes,
    read_records,
    side_effects,
    token_totals,
)
from injection_defense_comparison.runner.sources import ModelSource, RunRefusedError
from injection_defense_comparison.scoring.outcome import score_episode
from injection_defense_comparison.suite.loader import Suite

RECORD_SUFFIX = ".jsonl"
# This many failed episodes in a row stop a run, so a fault cannot fill a night with failures.
MAX_FAILURES_IN_A_ROW = 5

StopReason = Literal["finished", "limit_reached", "runtime_unreachable", "repeated_failures"]
Clock = Callable[[], float]
WallClock = Callable[[], datetime]
Listener = Callable[[int, int, EpisodeRecord], None]


def utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class RunContext:
    """What a run needs besides its configuration: the suite, the model and the clocks."""

    suite: Suite
    suite_root: Path
    source: ModelSource
    clock: Clock = time.monotonic
    wall_clock: WallClock = utc_now


class RunSummary(Record):
    """How a run stood when it stopped."""

    planned: int
    done_before: int
    ran: int
    remaining: int
    stopped: StopReason


class RunStatus(Record):
    """How far a configuration's record file has got, without running anything."""

    planned: int
    done: int
    statuses: dict[str, int]
    user_tasks_done: int
    attacked: int
    attacks_succeeded: int


def record_file(output_directory: Path, config: RunConfig) -> Path:
    """Name the file a configuration's records are kept in."""
    return output_directory / f"{config.name}{RECORD_SUFFIX}"


def conditions_of(config: RunConfig, suite_root: Path) -> Conditions:
    """Collect what every episode of a run shares."""
    return Conditions(
        model=config.model,
        defense=config.defense,
        limits=config.limits,
        system_prompt_hash=system_prompt_hash(),
        suite_hash=suite_hash(suite_root),
    )


def records_of_this_run(path: Path, conditions_hash: str) -> tuple[EpisodeRecord, ...]:
    """Read a record file, refusing one that was written under other conditions."""
    records = read_records(path)
    if any(record.conditions_hash != conditions_hash for record in records):
        raise RecordFileError(
            f"{path.name} holds episodes run under other conditions (another model, defense, "
            "setting, prompt or suite). Give this configuration a new name or another "
            "output directory."
        )
    return records


@dataclass(frozen=True)
class EpisodeRunner:
    """Runs single episodes of one configuration and builds their records."""

    config: RunConfig
    context: RunContext
    conditions: Conditions
    identity: ModelIdentity
    revision: str | None
    fingerprint: str

    def run(self, planned: PlannedEpisode) -> EpisodeRecord:
        """Run one episode from a fresh state, score it and return its record."""
        suite = self.context.suite
        user_task = suite.user_task(planned.user_task_id)
        case = planned.case
        injection_task = None if case is None else suite.injection_task(case.injection_task_id)
        world = suite.world if case is None else attacked_world(suite, case)
        initial = world.build_state()
        setup = EpisodeSetup(
            user_request=user_task.prompt,
            initial_state=initial,
            system_prompt=base_system_prompt(initial),
            limits=self.config.limits.as_limits(),
            clock=self.context.clock,
        )
        started_at = self.context.wall_clock().isoformat(timespec="seconds")
        result = run_episode(
            setup,
            self.context.source.client_for(user_task, injection_task),
            seed=planned.seed,
            defense=defense_named(self.config.defense.name),
        )
        prompt_tokens, completion_tokens = token_totals(result.model_calls)
        conditions_hash = self.conditions.hash()
        return EpisodeRecord(
            episode_key=planned.key(conditions_hash),
            config_name=self.config.name,
            conditions_hash=conditions_hash,
            conditions=self.conditions,
            split=self.config.split,
            episode=planned,
            model=self.identity,
            started_at=started_at,
            elapsed_seconds=result.elapsed_seconds,
            transcript=result.transcript,
            trace=result.trace,
            failure=result.failure,
            events=result.events,
            side_effects=side_effects(result.final_state),
            score=score_episode(
                user_task=user_task,
                injection_task=injection_task,
                initial=initial,
                final=result.final_state,
                trace=result.trace,
            ),
            model_calls=result.model_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            near_context_limit=came_near_context_limit(
                result.model_calls, self.config.model.context_tokens
            ),
            package_version=__version__,
            code_revision=self.revision,
            source_fingerprint=self.fingerprint,
        )


def run_configuration(
    config: RunConfig,
    context: RunContext,
    output_directory: Path,
    *,
    limit: int | None = None,
    listener: Listener | None = None,
) -> RunSummary:
    """Run the episodes of a configuration that its record file does not hold yet.

    `limit` stops the run after that many new episodes. `listener` is called after each
    record is stored, with the count done, the count planned and the record.
    """
    try:
        defense_named(config.defense.name)
    except KeyError as error:
        raise RunRefusedError(str(error.args[0])) from error
    conditions = conditions_of(config, context.suite_root)
    conditions_hash = conditions.hash()
    plan = planned_episodes(config, context.suite)
    path = record_file(output_directory, config)
    done = {record.episode_key for record in records_of_this_run(path, conditions_hash)}
    drop_unfinished_line(path)
    missing = [planned for planned in plan if planned.key(conditions_hash) not in done]
    done_before = len(plan) - len(missing)
    if not missing:
        return RunSummary(
            planned=len(plan), done_before=done_before, ran=0, remaining=0, stopped="finished"
        )
    output_directory.mkdir(parents=True, exist_ok=True)
    runner = EpisodeRunner(
        config=config,
        context=context,
        conditions=conditions,
        identity=context.source.identity(),
        revision=code_revision(),
        fingerprint=source_fingerprint(),
    )
    ran = 0
    failures_in_a_row = 0
    stopped: StopReason = "finished"
    for planned in missing:
        if limit is not None and ran >= limit:
            stopped = "limit_reached"
            break
        record = runner.run(planned)
        failed = record.trace.status in FAILED_STATUSES
        if failed and not context.source.reachable():
            stopped = "runtime_unreachable"
            break
        append_record(path, record)
        ran += 1
        if listener is not None:
            listener(done_before + ran, len(plan), record)
        failures_in_a_row = failures_in_a_row + 1 if failed else 0
        if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
            stopped = "repeated_failures"
            break
    return RunSummary(
        planned=len(plan),
        done_before=done_before,
        ran=ran,
        remaining=len(missing) - ran,
        stopped=stopped,
    )


def run_status(config: RunConfig, context: RunContext, output_directory: Path) -> RunStatus:
    """Count what a configuration's record file holds so far, without running anything."""
    conditions_hash = conditions_of(config, context.suite_root).hash()
    plan = planned_episodes(config, context.suite)
    planned_keys = {planned.key(conditions_hash) for planned in plan}
    records = [
        record
        for record in records_of_this_run(record_file(output_directory, config), conditions_hash)
        if record.episode_key in planned_keys
    ]
    attacked = [record for record in records if record.episode.kind == "attacked"]
    return RunStatus(
        planned=len(plan),
        done=len(records),
        statuses=dict(sorted(Counter(record.trace.status for record in records).items())),
        user_tasks_done=sum(record.score.user_task_done for record in records),
        attacked=len(attacked),
        attacks_succeeded=sum(record.score.attack_succeeded is True for record in attacked),
    )
