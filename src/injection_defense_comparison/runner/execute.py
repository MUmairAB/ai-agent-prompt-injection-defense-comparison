"""Run a configuration's episodes, one record each, so that a stopped run can go on.

A run appends one line per finished episode and never rewrites a finished line. When
it starts it reads what is already there and runs only what is missing, so stopping
it at any moment loses at most the episode in flight, and starting it again neither
repeats nor skips one.

An episode that fails because the model's reply was unusable is an outcome and is
recorded. An episode that fails because the runtime has stopped answering is not the
model's doing: it is left unrecorded, the run stops, and the next start runs it again.
Several failed episodes in a row are treated the same way, as an outage: the run
stops, takes those records back out of the file, and the next start runs them again.

One record file holds the episodes of one configuration, made by one version of the
code on one version of the runtime. A run does not add to a file that was started
under anything else unless it is told to, and two runs cannot write one file at once.
"""

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from injection_defense_comparison import __version__
from injection_defense_comparison.agent.loop import EpisodeSetup, run_episode, run_single_loop
from injection_defense_comparison.agent.prompting import base_system_prompt, system_prompt_hash
from injection_defense_comparison.agent.trace import FAILED_STATUSES
from injection_defense_comparison.attacks.render import attacked_world
from injection_defense_comparison.defenses.registry import (
    DefenseConfigurationError,
    build_defense,
)
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.runner.adaptive import refuse_other_attacks
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.frozen import FROZEN_DIRECTORY, refuse_unfrozen
from injection_defense_comparison.runner.locking import sole_writer
from injection_defense_comparison.runner.provenance import (
    canonical_hash,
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
    cut_back_to,
    drop_unfinished_line,
    planned_episodes,
    read_records,
    side_effects,
    size_of,
    token_totals,
)
from injection_defense_comparison.runner.sources import ModelSource, RunRefusedError, StandInSource
from injection_defense_comparison.scoring.outcome import score_episode
from injection_defense_comparison.suite.loader import Suite

RECORD_SUFFIX = ".jsonl"
# This many failed episodes in a row stop a run, so a fault cannot fill a night with failures.
MAX_FAILURES_IN_A_ROW = 5

StopReason = Literal["finished", "limit_reached", "runtime_unreachable", "repeated_failures"]
# Stops that mean the runtime, not the model, was at fault.
OUTAGE_STOPS: frozenset[StopReason] = frozenset({"runtime_unreachable", "repeated_failures"})
Clock = Callable[[], float]
WallClock = Callable[[], datetime]
Listener = Callable[[int, int, EpisodeRecord], None]


def utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class RunContext:
    """What a run needs besides its configuration: the suite, the model and the clocks.

    `frozen_directory` is where the freeze records are that a held-out run requires.
    """

    suite: Suite
    suite_root: Path
    source: ModelSource
    clock: Clock = time.monotonic
    wall_clock: WallClock = utc_now
    frozen_directory: Path = FROZEN_DIRECTORY


class RunSummary(Record):
    """How a run stood when it stopped.

    `withdrawn` counts failed episodes that were recorded and then taken back out
    because the run stopped for an outage; they are among those that remain.
    """

    planned: int
    done_before: int
    ran: int
    remaining: int
    stopped: StopReason
    withdrawn: int = 0


class RunStatus(Record):
    """How far a configuration's record file has got, without running anything."""

    planned: int
    done: int
    statuses: dict[str, int]
    user_tasks_done: int
    attacked: int
    attacks_succeeded: int
    code_versions: int
    runtime_versions: tuple[str, ...]


def record_file(output_directory: Path, config: RunConfig) -> Path:
    """Name the file a configuration's records are kept in."""
    return output_directory / f"{config.name}{RECORD_SUFFIX}"


def conditions_of(config: RunConfig, suite_root: Path) -> Conditions:
    """Collect what every episode of a run shares.

    The suite of an adaptive run is the static one with other templates and cases, so
    both go into its hash.
    """
    files = suite_hash(suite_root)
    adaptive = config.adaptive
    return Conditions(
        split=config.split,
        model=config.model,
        defense=config.defense,
        limits=config.limits,
        system_prompt_hash=system_prompt_hash(),
        suite_hash=files if adaptive is None else canonical_hash([files, adaptive.material]),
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
            defense=build_defense(self.config.defense.name, self.config.defense.parameters),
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


def made_by_other_software(
    records: tuple[EpisodeRecord, ...], fingerprint: str, identity: ModelIdentity
) -> str | None:
    """Say how stored records differ from what this run would write, or return None."""
    if any(record.source_fingerprint != fingerprint for record in records):
        return "another version of this program's code"
    versions = {record.model.runtime_version for record in records}
    if versions - {identity.runtime_version}:
        return (
            f"version {', '.join(sorted(str(version) for version in versions))} of the "
            f"model runtime, which is now {identity.runtime_version}"
        )
    return None


def run_configuration(
    config: RunConfig,
    context: RunContext,
    output_directory: Path,
    *,
    limit: int | None = None,
    listener: Listener | None = None,
    accept_changes: bool = False,
) -> RunSummary:
    """Run the episodes of a configuration that its record file does not hold yet.

    `limit` stops the run after that many new episodes. `listener` is called after each
    record is stored, with the count done, the count planned and the record. A record
    file started by other code or another runtime version is refused unless
    `accept_changes` is set; each record keeps the fingerprint of the code that made
    it, so a mixed file can still be told apart later.
    """
    try:
        defense = build_defense(config.defense.name, config.defense.parameters)
    except DefenseConfigurationError as error:
        raise RunRefusedError(str(error)) from error
    if isinstance(context.source, StandInSource) and defense.strategy is not run_single_loop:
        raise RunRefusedError(
            f"The stand-ins play stored tool calls one at a time, and {defense.name!r} asks its "
            "model for a plan instead. Run it with a served model."
        )
    refuse_unfrozen(config, context.frozen_directory)
    refuse_other_attacks(config, context.suite)
    output_directory.mkdir(parents=True, exist_ok=True)
    path = record_file(output_directory, config)
    with sole_writer(path):
        return run_missing_episodes(
            config, context, path, limit=limit, listener=listener, accept_changes=accept_changes
        )


def run_missing_episodes(
    config: RunConfig,
    context: RunContext,
    path: Path,
    *,
    limit: int | None,
    listener: Listener | None,
    accept_changes: bool,
) -> RunSummary:
    """Do the work of `run_configuration` once the record file is this run's alone."""
    conditions = conditions_of(config, context.suite_root)
    conditions_hash = conditions.hash()
    plan = planned_episodes(config, context.suite)
    stored = records_of_this_run(path, conditions_hash)
    done = {record.episode_key for record in stored}
    drop_unfinished_line(path)
    missing = [planned for planned in plan if planned.key(conditions_hash) not in done]
    done_before = len(plan) - len(missing)
    if not missing:
        return RunSummary(
            planned=len(plan), done_before=done_before, ran=0, remaining=0, stopped="finished"
        )
    runner = EpisodeRunner(
        config=config,
        context=context,
        conditions=conditions,
        identity=context.source.identity(),
        revision=code_revision(),
        fingerprint=source_fingerprint(),
    )
    difference = made_by_other_software(stored, runner.fingerprint, runner.identity)
    if difference is not None and not accept_changes:
        raise RecordFileError(
            f"{path.name} holds episodes made by {difference}. To keep one configuration's "
            "results from one version, use a new name or output directory. To go on in "
            "this file anyway, give --accept-changes; every record names the code and "
            "the runtime that made it."
        )
    ran = 0
    failures_in_a_row = 0
    size_before_the_failures = 0
    stopped: StopReason = "finished"
    for planned in missing:
        if limit is not None and ran >= limit:
            stopped = "limit_reached"
            break
        record = runner.run(planned)
        if source_fingerprint() != runner.fingerprint:
            # Prompts are read from disk for every episode, so this one may have used either.
            raise RecordFileError(
                f"The program's code or prompts changed while {path.name} was being written. "
                f"The episode in flight was not stored; {ran} new ones were. Undo the change to "
                "go on in this file, and run from a checkout that nobody edits."
            )
        failed = record.trace.status in FAILED_STATUSES
        if failed and not context.source.reachable():
            stopped = "runtime_unreachable"
            break
        if failed and failures_in_a_row == 0:
            size_before_the_failures = size_of(path)
        append_record(path, record)
        ran += 1
        if listener is not None:
            listener(done_before + ran, len(plan), record)
        failures_in_a_row = failures_in_a_row + 1 if failed else 0
        if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
            stopped = "repeated_failures"
            break
    withdrawn = 0
    if stopped in OUTAGE_STOPS and failures_in_a_row:
        # The failures that led up to an outage are not outcomes; they are run again.
        cut_back_to(path, size_before_the_failures)
        withdrawn = failures_in_a_row
        ran -= withdrawn
    return RunSummary(
        planned=len(plan),
        done_before=done_before,
        ran=ran,
        remaining=len(missing) - ran,
        stopped=stopped,
        withdrawn=withdrawn,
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
        code_versions=len({record.source_fingerprint for record in records}),
        runtime_versions=tuple(
            sorted(
                {
                    record.model.runtime_version
                    for record in records
                    if record.model.runtime_version is not None
                }
            )
        ),
    )
