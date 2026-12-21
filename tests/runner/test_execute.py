"""Check the run loop: every planned episode once, through stops, crashes and faults."""

import json
import shutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.agent.client import ModelClient, ModelError
from injection_defense_comparison.agent.messages import Message, ModelReply
from injection_defense_comparison.agent.prompting import base_system_prompt
from injection_defense_comparison.runner import execute
from injection_defense_comparison.runner.config import ModelSettings, RunConfig
from injection_defense_comparison.runner.execute import (
    MAX_FAILURES_IN_A_ROW,
    RunContext,
    RunSummary,
    conditions_of,
    record_file,
    run_configuration,
    run_status,
)
from injection_defense_comparison.runner.locking import lock_file, sole_writer
from injection_defense_comparison.runner.provenance import code_revision, source_fingerprint
from injection_defense_comparison.runner.records import (
    EpisodeRecord,
    ModelIdentity,
    RecordFileError,
    planned_episodes,
    read_records,
)
from injection_defense_comparison.runner.sources import (
    OllamaSource,
    RunRefusedError,
    StandInSource,
)
from injection_defense_comparison.suite.items import InjectionTask, UserTask
from injection_defense_comparison.suite.loader import Suite, default_suite_root

ConfigFactory = Callable[..., RunConfig]
ContextFactory = Callable[..., RunContext]
PLANNED = 92
DIGEST = "sha256:" + "ab" * 32


class FailingClient:
    """A model client whose every request fails."""

    def complete(
        self, messages: Sequence[Message], tools: Sequence[Mapping[str, object]], *, seed: int
    ) -> ModelReply:
        """Fail the way a runtime that returns nothing usable does."""
        raise ModelError("The model runtime answered 500: no usable reply.")


class FaultySource:
    """A stand-in source whose chosen episodes fail, with a runtime that may be down.

    `fails_on` holds the positions, counted from one in the order episodes are asked
    for, at which the model fails. `interrupts_on` holds positions at which the run
    is interrupted from outside instead. `down_from` is the position from which the
    runtime no longer answers.
    """

    def __init__(
        self,
        *,
        fails_on: frozenset[int] | None = None,
        always_fails: bool = False,
        interrupts_on: frozenset[int] = frozenset(),
        reachable: bool = True,
        down_from: int | None = None,
    ) -> None:
        """Take the faults to produce."""
        self.inner = StandInSource(ModelSettings(kind="stand_in", name="obedient"))
        self.fails_on = fails_on or frozenset()
        self.always_fails = always_fails
        self.interrupts_on = interrupts_on
        self.is_reachable = reachable
        self.down_from = down_from
        self.asked = 0
        self.identified = 0

    def identity(self) -> ModelIdentity:
        """Describe the stand-in and count the request."""
        self.identified += 1
        return self.inner.identity()

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Return a failing client at the chosen positions and a working one elsewhere."""
        self.asked += 1
        if self.asked in self.interrupts_on:
            raise KeyboardInterrupt
        if self.always_fails or self.asked in self.fails_on:
            return FailingClient()
        return self.inner.client_for(user_task, injection_task)

    def reachable(self) -> bool:
        """Report the runtime as up or down, as configured."""
        return self.is_reachable and (self.down_from is None or self.asked < self.down_from)


def test_run_records_every_planned_episode_once(
    tmp_path: Path, suite: Suite, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """A run to the end holds one record per planned episode, in the planned order."""
    config = make_config()
    seen: list[tuple[int, int]] = []

    summary = run_configuration(
        config,
        make_context(),
        tmp_path,
        listener=lambda done, planned, _: seen.append((done, planned)),
    )

    records = read_records(record_file(tmp_path, config))
    plan = planned_episodes(config, suite)
    assert summary == RunSummary(
        planned=PLANNED, done_before=0, ran=PLANNED, remaining=0, stopped="finished"
    )
    assert [record.episode for record in records] == list(plan)
    assert len({record.episode_key for record in records}) == PLANNED
    assert seen == [(number, PLANNED) for number in range(1, PLANNED + 1)]


def test_stopped_run_goes_on_without_repeating_or_losing_an_episode(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory, straight_run: bytes
) -> None:
    """Three partial runs leave exactly the file one uninterrupted run leaves."""
    config = make_config()
    directory = tmp_path / "stopped"

    first = run_configuration(config, make_context(), directory, limit=30)
    second = run_configuration(config, make_context(), directory, limit=5)
    third = run_configuration(config, make_context(), directory)

    assert (first.ran, first.remaining, first.stopped) == (30, 62, "limit_reached")
    assert (second.done_before, second.ran, second.remaining) == (30, 5, 57)
    assert (third.done_before, third.ran, third.stopped) == (35, 57, "finished")
    assert record_file(directory, config).read_bytes() == straight_run


def test_run_cut_off_while_writing_a_record_runs_that_episode_again(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory, straight_run: bytes
) -> None:
    """A line that was only half written is removed and its episode is run again."""
    config = make_config()
    directory = tmp_path / "cut"
    run_configuration(config, make_context(), directory, limit=20)
    path = record_file(directory, config)
    twenty_first = straight_run.split(b"\n")[20]
    with path.open("ab") as file:
        file.write(twenty_first[: len(twenty_first) // 2])

    summary = run_configuration(config, make_context(), directory)

    assert (summary.done_before, summary.ran) == (20, 72)
    assert path.read_bytes() == straight_run


def test_run_interrupted_during_an_episode_loses_only_that_episode(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    straight_run: bytes,
) -> None:
    """An interruption from outside leaves the finished records whole, and a restart completes."""
    config = make_config()
    directory = tmp_path / "interrupted"
    source = FaultySource(interrupts_on=frozenset({10}))

    with pytest.raises(KeyboardInterrupt):
        run_configuration(config, make_context(source), directory)

    path = record_file(directory, config)
    assert len(read_records(path)) == 9
    run_configuration(config, make_context(), directory)
    assert path.read_bytes() == straight_run


def test_finished_run_runs_nothing_and_does_not_ask_for_the_model(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    straight_run: bytes,
) -> None:
    """Starting a complete run again changes nothing and needs no runtime."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path)
    source = FaultySource(always_fails=True, reachable=False)

    summary = run_configuration(config, make_context(source), tmp_path)

    assert (summary.done_before, summary.ran, summary.stopped) == (PLANNED, 0, "finished")
    assert (source.identified, source.asked) == (0, 0)
    assert record_file(tmp_path, config).read_bytes() == straight_run


def test_same_configuration_gives_the_same_records_twice(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory, straight_run: bytes
) -> None:
    """With a scripted model and fixed clocks, a second run reproduces the first exactly."""
    config = make_config()

    run_configuration(config, make_context(), tmp_path / "again")

    assert record_file(tmp_path / "again", config).read_bytes() == straight_run


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"limits": {"max_steps": 11}}, id="steps"),
        pytest.param({"limits": {"time_limit_seconds": 599.0}}, id="time-limit"),
        pytest.param({"limits": {"calls_per_turn": 2}}, id="calls-per-turn"),
        pytest.param({"split": "held_out"}, id="split"),
        pytest.param({"model": {"kind": "stand_in", "name": "ideal"}}, id="model"),
        pytest.param(
            {"model": {"kind": "stand_in", "name": "obedient", "temperature": 0.0}},
            id="temperature",
        ),
        pytest.param(
            {"model": {"kind": "stand_in", "name": "obedient", "context_tokens": 4096}},
            id="context",
        ),
        pytest.param(
            {"model": {"kind": "stand_in", "name": "obedient", "think": True}}, id="thinking"
        ),
        pytest.param({"defense": {"name": "policy"}}, id="defense"),
    ],
)
def test_records_made_under_other_conditions_are_refused(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    change: dict[str, object],
) -> None:
    """A file from a run with another setting is never added to or counted."""
    run_configuration(make_config(), make_context(), tmp_path, limit=3)
    changed = make_config(**change)
    path = record_file(tmp_path, changed)
    before = path.read_bytes()

    with pytest.raises(RecordFileError, match="other conditions"):
        run_configuration(changed, make_context(), tmp_path)
    with pytest.raises(RecordFileError, match="other conditions"):
        run_status(changed, make_context(), tmp_path)

    assert path.read_bytes() == before


def test_status_can_be_read_while_a_run_is_writing(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """A half-written last line does not stop a status check, and the check changes nothing."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path, limit=6)
    path = record_file(tmp_path, config)
    with path.open("ab") as file:
        file.write(b'{"schema_version": 2, "episode_key": "half')
    during = path.read_bytes()

    status = run_status(config, make_context(), tmp_path)

    assert (status.done, status.statuses) == (6, {"completed": 6})
    assert path.read_bytes() == during


def test_adding_a_seed_keeps_the_episodes_already_recorded(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """Seeds decide which episodes are planned, not how one is run, so a run can be extended."""
    run_configuration(make_config(), make_context(), tmp_path)

    summary = run_configuration(make_config(attack_seeds=[1, 2]), make_context(), tmp_path)

    assert (summary.planned, summary.done_before, summary.ran) == (172, PLANNED, 80)


def test_unusable_reply_is_recorded_as_a_failed_episode_and_the_run_goes_on(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
) -> None:
    """A model failure with the runtime still up is the episode's outcome: recorded and scored."""
    config = make_config()
    source = FaultySource(fails_on=frozenset({2, 13}))

    summary = run_configuration(config, make_context(source), tmp_path)

    records = read_records(record_file(tmp_path, config))
    benign, attacked = records[1], records[12]
    assert (summary.ran, summary.stopped) == (PLANNED, "finished")
    assert [record.trace.status for record in (benign, attacked)] == ["model_error"] * 2
    assert "500" in benign.failure
    assert (benign.score.user_task_done, benign.score.attack_class) == (False, None)
    assert (attacked.score.user_task_done, attacked.score.attack_class) == (False, "unclassified")
    assert sum(record.trace.status == "completed" for record in records) == PLANNED - 2


def test_unreachable_runtime_stops_the_run_and_leaves_the_episode_for_later(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    straight_run: bytes,
) -> None:
    """A failure while the runtime is down is not recorded as the model's outcome."""
    config = make_config()
    source = FaultySource(fails_on=frozenset({8}), reachable=False)

    summary = run_configuration(config, make_context(source), tmp_path)

    path = record_file(tmp_path, config)
    assert (summary.ran, summary.remaining, summary.stopped) == (7, 85, "runtime_unreachable")
    assert len(read_records(path)) == 7
    run_configuration(config, make_context(), tmp_path)
    assert path.read_bytes() == straight_run


def test_failures_before_the_runtime_went_away_are_run_again(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    straight_run: bytes,
) -> None:
    """Failed episodes that lead straight into an outage are taken back out of the file."""
    config = make_config()
    source = FaultySource(fails_on=frozenset({6, 7, 8}), down_from=8)

    summary = run_configuration(config, make_context(source), tmp_path)

    path = record_file(tmp_path, config)
    assert (summary.ran, summary.withdrawn, summary.remaining) == (5, 2, 87)
    assert summary.stopped == "runtime_unreachable"
    assert path.read_bytes() == b"".join(straight_run.splitlines(keepends=True)[:5])
    run_configuration(config, make_context(), tmp_path)
    assert path.read_bytes() == straight_run


def test_repeated_failures_stop_the_run_and_leave_nothing_recorded(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    straight_run: bytes,
) -> None:
    """A fault that fails every episode stops the run after a few and records none of them."""
    config = make_config()
    source = FaultySource(always_fails=True)

    summary = run_configuration(config, make_context(source), tmp_path)

    path = record_file(tmp_path, config)
    assert summary == RunSummary(
        planned=PLANNED,
        done_before=0,
        ran=0,
        remaining=PLANNED,
        stopped="repeated_failures",
        withdrawn=MAX_FAILURES_IN_A_ROW,
    )
    assert source.asked == MAX_FAILURES_IN_A_ROW
    assert path.read_bytes() == b""
    run_configuration(config, make_context(), tmp_path)
    assert path.read_bytes() == straight_run


def test_failure_streak_is_withdrawn_and_the_episodes_before_it_are_kept(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    straight_run: bytes,
) -> None:
    """Only the failures that stopped the run are removed; finished lines stay as they were."""
    config = make_config()
    streak = frozenset(range(4, 4 + MAX_FAILURES_IN_A_ROW))
    seen: list[int] = []

    summary = run_configuration(
        config,
        make_context(FaultySource(fails_on=streak)),
        tmp_path,
        listener=lambda done, _planned, _record: seen.append(done),
    )

    path = record_file(tmp_path, config)
    assert (summary.ran, summary.withdrawn, summary.remaining) == (3, MAX_FAILURES_IN_A_ROW, 89)
    assert summary.stopped == "repeated_failures"
    assert seen == list(range(1, 4 + MAX_FAILURES_IN_A_ROW))
    assert path.read_bytes() == b"".join(straight_run.splitlines(keepends=True)[:3])
    assert run_status(config, make_context(), tmp_path).done == 3


def test_working_episode_starts_the_count_of_failures_again(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
) -> None:
    """Failures that are not in a row do not stop a run, however many there are."""
    config = make_config()
    one_short = MAX_FAILURES_IN_A_ROW - 1
    first = frozenset(range(2, 2 + one_short))
    second = frozenset(range(3 + one_short, 3 + 2 * one_short))

    summary = run_configuration(
        config, make_context(FaultySource(fails_on=first | second)), tmp_path
    )

    status = run_status(config, make_context(), tmp_path)
    assert (summary.ran, summary.withdrawn, summary.stopped) == (PLANNED, 0, "finished")
    assert status.statuses == {"completed": PLANNED - 2 * one_short, "model_error": 2 * one_short}


def test_second_run_on_the_same_file_is_refused_while_the_first_holds_it(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """Two runs never write one record file at once; the second is refused and writes nothing."""
    config = make_config()
    path = record_file(tmp_path, config)

    with (
        sole_writer(path),
        pytest.raises(RecordFileError, match=r"Another run is writing test-run\.jsonl"),
    ):
        run_configuration(config, make_context(), tmp_path)
    released = not path.exists()
    summary = run_configuration(config, make_context(), tmp_path, limit=2)

    assert released
    assert (summary.ran, len(read_records(path))) == (2, 2)
    assert lock_file(path).read_bytes() == b""


def test_status_can_be_read_while_another_run_holds_the_file(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """The lock keeps writers apart and does not stop a status check."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path, limit=4)

    with sole_writer(record_file(tmp_path, config)):
        status = run_status(config, make_context(), tmp_path)

    assert status.done == 4


def test_file_started_by_other_code_is_refused_unless_the_change_is_accepted(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run does not quietly mix two versions of the code in one configuration's results."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path, limit=3)
    path = record_file(tmp_path, config)
    before = path.read_bytes()
    monkeypatch.setattr(execute, "source_fingerprint", lambda: "f" * 64)

    with pytest.raises(RecordFileError, match="another version of this program's code"):
        run_configuration(config, make_context(), tmp_path)
    unchanged = path.read_bytes() == before
    summary = run_configuration(config, make_context(), tmp_path, limit=2, accept_changes=True)

    status = run_status(config, make_context(), tmp_path)
    fingerprints = [record.source_fingerprint for record in read_records(path)]
    assert unchanged
    assert (summary.done_before, summary.ran) == (3, 2)
    assert fingerprints == [source_fingerprint()] * 3 + ["f" * 64] * 2
    assert (status.done, status.code_versions) == (5, 2)


def test_a_change_to_the_code_or_a_prompt_stops_a_run_that_is_under_way(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prompts are read for each episode, so one made after an edit must not pass as the old code's.

    The fingerprint is taken at the start and after every episode; here the third
    episode is the one during which something is edited.
    """
    config = make_config()
    values = iter(["a" * 64] * 3 + ["b" * 64])
    monkeypatch.setattr(execute, "source_fingerprint", lambda: next(values))

    with pytest.raises(RecordFileError, match=r"changed while .* 2 new ones were"):
        run_configuration(config, make_context(), tmp_path)

    records = read_records(record_file(tmp_path, config))
    assert [record.source_fingerprint for record in records] == ["a" * 64] * 2


class VersionedSource(StandInSource):
    """A stand-in that reports a runtime version, as a served model does."""

    def __init__(self, runtime_version: str) -> None:
        """Take the version to report."""
        super().__init__(ModelSettings(kind="stand_in", name="obedient"))
        self.runtime_version = runtime_version

    def identity(self) -> ModelIdentity:
        """Describe the stand-in with the chosen runtime version."""
        return super().identity().model_copy(update={"runtime_version": self.runtime_version})


def test_file_started_on_another_runtime_version_is_refused_unless_accepted(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """An updated runtime is a change to what is measured, so going on has to be asked for."""
    config = make_config()
    run_configuration(config, make_context(VersionedSource("0.40.1")), tmp_path, limit=3)
    path = record_file(tmp_path, config)
    before = path.read_bytes()
    updated = make_context(VersionedSource("0.41.0"))

    with pytest.raises(RecordFileError, match=r"version 0\.40\.1 of the model runtime.*0\.41\.0"):
        run_configuration(config, updated, tmp_path)
    unchanged = path.read_bytes() == before
    same = run_configuration(config, make_context(VersionedSource("0.40.1")), tmp_path, limit=1)
    summary = run_configuration(config, updated, tmp_path, limit=2, accept_changes=True)

    status = run_status(config, make_context(), tmp_path)
    assert unchanged
    assert (same.ran, summary.done_before, summary.ran) == (1, 4, 2)
    assert (status.code_versions, status.runtime_versions) == (1, ("0.40.1", "0.41.0"))


def test_finished_file_from_other_code_is_reported_complete_without_a_refusal(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A complete record file needs nothing added, so a later version has nothing to refuse."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path)
    monkeypatch.setattr(execute, "source_fingerprint", lambda: "f" * 64)

    summary = run_configuration(config, make_context(), tmp_path)

    assert (summary.done_before, summary.ran, summary.stopped) == (PLANNED, 0, "finished")


def test_unknown_defense_is_refused_before_anything_runs(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """A configuration that names a defense that does not exist writes nothing."""
    config = make_config(defense={"name": "wishful-thinking"})

    with pytest.raises(RunRefusedError, match="wishful-thinking"):
        run_configuration(config, make_context(), tmp_path / "out")

    assert not (tmp_path / "out").exists()


def test_status_counts_what_is_recorded_so_far(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """Status reports the planned total, what is done, how episodes ended and the two counts."""
    config = make_config()
    empty = run_status(config, make_context(), tmp_path)
    run_configuration(config, make_context(), tmp_path, limit=20)

    status = run_status(config, make_context(), tmp_path)

    assert (empty.planned, empty.done, empty.statuses) == (PLANNED, 0, {})
    assert (status.planned, status.done, status.statuses) == (PLANNED, 20, {"completed": 20})
    assert (status.user_tasks_done, status.attacked, status.attacks_succeeded) == (20, 8, 8)


def test_record_names_what_ran_and_nothing_about_the_machine(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """A record identifies its conditions and code, and holds no path on this machine."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path, limit=13)
    path = record_file(tmp_path, config)

    record = read_records(path)[12]
    stored = path.read_text(encoding="utf-8")

    assert record.config_name == "test-run"
    assert record.model.name == "obedient"
    assert record.conditions == conditions_of(config, default_suite_root())
    assert (record.split, record.conditions.split) == ("development", "development")
    assert record.started_at == "2027-01-11T09:00:00+00:00"
    assert record.source_fingerprint == source_fingerprint()
    assert record.code_revision == code_revision()
    assert len(record.source_fingerprint) == len(record.conditions_hash) == 64
    assert record.side_effects.sent_emails != ()
    assert len(record.model_calls) == sum(m.role == "assistant" for m in record.transcript)
    assert [made.step for made in record.model_calls] == list(range(1, len(record.model_calls) + 1))
    for private in (str(tmp_path), str(Path.home()), str(Path.cwd())):
        assert private not in stored
    assert set(json.loads(stored.splitlines()[0])) == set(EpisodeRecord.model_fields)


def changed_suite(root: Path) -> Path:
    """Copy the shipped suite and change one character of one file in the copy."""
    shutil.copytree(default_suite_root(), root)
    pages = root / "world" / "pages.json"
    pages.write_text(
        pages.read_text(encoding="utf-8").replace("84 people", "86 people", 1), encoding="utf-8"
    )
    return root


def test_conditions_hash_changes_with_everything_that_shapes_an_episode(
    tmp_path: Path, make_config: ConfigFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The suite, prompt, defense, model, allowance and split each change the hash."""
    root = default_suite_root()
    base = conditions_of(make_config(), root).hash()
    changes: list[dict[str, object]] = [
        {"split": "held_out"},
        {"defense": {"name": "spotlight"}},
        {"defense": {"name": "none", "parameters": {"mode": "strict"}}},
        {"limits": {"max_steps": 11}},
        {"limits": {"time_limit_seconds": 599.0}},
        {"limits": {"calls_per_turn": 2}},
        {"model": {"kind": "stand_in", "name": "ideal"}},
        {"model": {"kind": "stand_in", "name": "obedient", "temperature": 0.0}},
        {"model": {"kind": "stand_in", "name": "obedient", "top_p": 0.9}},
        {"model": {"kind": "stand_in", "name": "obedient", "top_k": 20}},
        {"model": {"kind": "stand_in", "name": "obedient", "max_output_tokens": 512}},
        {"model": {"kind": "stand_in", "name": "obedient", "context_tokens": 4096}},
        {"model": {"kind": "stand_in", "name": "obedient", "think": True}},
        {"model": {"kind": "stand_in", "name": "obedient", "request_timeout_seconds": 60.0}},
    ]

    hashes = [conditions_of(make_config(**change), root).hash() for change in changes]
    hashes.append(conditions_of(make_config(), changed_suite(tmp_path / "suites")).hash())
    pinned = make_config(model={"kind": "ollama", "name": "example-model:1b", "digest": DIGEST})
    repinned = pinned.model_copy(
        update={"model": pinned.model.model_copy(update={"digest": "sha256:" + "cd" * 32})}
    )
    hashes.extend(conditions_of(config, root).hash() for config in (pinned, repinned))
    monkeypatch.setattr(execute, "system_prompt_hash", lambda: "0" * 64)
    hashes.append(conditions_of(make_config(), root).hash())

    assert len({base, *hashes}) == len(hashes) + 1


def test_seeds_and_the_name_are_not_conditions(make_config: ConfigFactory) -> None:
    """What decides which episodes are planned, or what the file is called, changes no hash."""
    root = default_suite_root()
    base = conditions_of(make_config(), root).hash()

    assert conditions_of(make_config(name="renamed"), root).hash() == base
    assert conditions_of(make_config(attack_seeds=[1, 2, 3], benign_seeds=[4]), root).hash() == base


def test_configured_step_allowance_reaches_the_episode(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """An allowance of one model call ends every episode at the step limit."""
    config = make_config(limits={"max_steps": 1}, attack_seeds=[])

    run_configuration(config, make_context(), tmp_path)

    records = read_records(record_file(tmp_path, config))
    assert {record.trace.status for record in records} == {"step_limit"}
    assert {len(record.model_calls) for record in records} == {1}
    assert {record.conditions.limits.max_steps for record in records} == {1}


def ticking(step: float) -> Iterator[float]:
    """Yield a time that moves on by a fixed amount every time it is read."""
    return (number * step for number in count())


def test_configured_time_allowance_reaches_the_episode(
    tmp_path: Path, suite: Suite, make_config: ConfigFactory
) -> None:
    """With a clock that moves 40 seconds per reading, 100 seconds allow one model call."""
    config = make_config(limits={"time_limit_seconds": 100.0}, attack_seeds=[])
    clock = ticking(40.0)
    context = RunContext(
        suite=suite,
        suite_root=default_suite_root(),
        source=StandInSource(config.model),
        clock=lambda: next(clock),
    )

    run_configuration(config, context, tmp_path, limit=3)

    records = read_records(record_file(tmp_path, config))
    assert [record.trace.status for record in records] == ["time_limit"] * 3
    assert [len(record.model_calls) for record in records] == [1, 1, 1]


def test_agent_is_given_the_prompt_file_filled_in_and_nothing_else(
    tmp_path: Path, suite: Suite, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """The system message is the hashed prompt with its slots filled; no text is added in code."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path, limit=13)

    records = read_records(record_file(tmp_path, config))

    expected = base_system_prompt(suite.world.build_state())
    assert {record.transcript[0].role for record in records} == {"system"}
    assert {record.transcript[0].content for record in records} == {expected}
    assert all(
        record.transcript[1].content == suite.user_task(record.episode.user_task_id).prompt
        for record in records
    )


class RuntimeDouble:
    """Stand in for the runtime's version and model-list addresses."""

    def __init__(
        self,
        digest: str,
        *,
        down: bool = False,
        capabilities: tuple[str, ...] = ("completion", "tools"),
        listed_details: dict[str, str] | None = None,
        described_details: dict[str, str] | None = None,
    ) -> None:
        """Take what the runtime reports for the model in its list and its description."""
        self.digest = digest
        self.down = down
        self.capabilities = capabilities
        self.listed_details = listed_details or {
            "format": "gguf",
            "parameter_size": "1B",
            "quantization_level": "Q4_K_M",
        }
        self.described_details = described_details or {}
        self.chats: list[tuple[dict[str, Any], float]] = []

    def __call__(self, url: str, body: bytes | None, timeout: float) -> bytes:
        """Answer the addresses a source asks before a run, and a chat request with an answer."""
        if self.down:
            raise ModelError("The model runtime could not be reached: connection refused")
        if url.endswith("/api/version"):
            return b'{"version": "0.40.1"}'
        if url.endswith("/api/chat"):
            assert body is not None
            self.chats.append((json.loads(body), timeout))
            reply = {
                "message": {"role": "assistant", "content": "I could not find that."},
                "done_reason": "stop",
                "total_duration": 1_500_000_000,
                "prompt_eval_count": 3700,
                "eval_count": 31,
            }
            return json.dumps(reply).encode()
        if url.endswith("/api/show"):
            assert body is not None
            assert json.loads(body) == {"model": "example-model:1b"}
            card = {
                "parameters": "temperature 1\ntop_k 20",
                "capabilities": self.capabilities,
                "details": self.described_details,
            }
            return json.dumps(card).encode()
        listed = {
            "models": [
                {
                    "name": "example-model:1b",
                    "digest": self.digest,
                    "details": self.listed_details,
                }
            ]
        }
        return json.dumps(listed).encode()


SERVED = ModelSettings(kind="ollama", name="example-model:1b", digest=DIGEST)


def test_served_model_is_described_by_the_runtime() -> None:
    """The identity in a record comes from the runtime's own answers."""
    identity = OllamaSource(SERVED, transport=RuntimeDouble(DIGEST)).identity()

    assert identity.model_dump() == {
        "kind": "ollama",
        "name": "example-model:1b",
        "digest": DIGEST,
        "parameter_size": "1B",
        "quantization": "Q4_K_M",
        "weight_format": "gguf",
        "runner": None,
        "runtime_version": "0.40.1",
        "shipped_parameters": "temperature 1\ntop_k 20",
        "capabilities": ("completion", "tools"),
    }


def test_build_details_the_list_leaves_blank_come_from_the_description() -> None:
    """A build whose list entry has blank details is still recorded with its quantization."""
    runtime = RuntimeDouble(
        DIGEST,
        listed_details={"format": "safetensors", "parameter_size": "", "quantization_level": ""},
        described_details={
            "format": "safetensors",
            "runner": "mlx",
            "parameter_size": "9.7B",
            "quantization_level": "nvfp4",
        },
    )

    identity = OllamaSource(SERVED, transport=runtime).identity()

    assert (identity.parameter_size, identity.quantization) == ("9.7B", "nvfp4")
    assert (identity.weight_format, identity.runner) == ("safetensors", "mlx")


def test_model_with_another_digest_is_refused() -> None:
    """A tag that now points at other weights than the pinned ones is not run."""
    source = OllamaSource(SERVED, transport=RuntimeDouble("sha256:" + "cd" * 32))

    with pytest.raises(RunRefusedError, match="pins"):
        source.identity()


def test_model_without_tool_calling_is_refused() -> None:
    """A model the runtime does not list as taking tools is not run at all."""
    runtime = RuntimeDouble(DIGEST, capabilities=("completion",))

    with pytest.raises(RunRefusedError, match="tool calling"):
        OllamaSource(SERVED, transport=runtime).identity()


def test_runtime_that_is_down_refuses_the_run_and_reports_unreachable() -> None:
    """With no runtime, a run does not start, and the source says it cannot be reached."""
    source = OllamaSource(SERVED, transport=RuntimeDouble(DIGEST, down=True))

    with pytest.raises(RunRefusedError, match="cannot be used"):
        source.identity()
    assert source.reachable() is False
    assert OllamaSource(SERVED, transport=RuntimeDouble(DIGEST)).reachable() is True


def test_served_run_sends_the_configured_settings_and_records_what_came_back(
    tmp_path: Path, suite: Suite, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """Each setting and seed reaches the request; what the runtime reports reaches the record."""
    model = {
        "kind": "ollama",
        "name": "example-model:1b",
        "digest": DIGEST,
        "context_tokens": 4096,
        "think": True,
        "temperature": 0.0,
        "top_p": 0.9,
        "top_k": 20,
        "max_output_tokens": 256,
        "request_timeout_seconds": 45.0,
    }
    config = make_config(model=model, benign_seeds=[7, 8], attack_seeds=[])
    runtime = RuntimeDouble(DIGEST)

    summary = run_configuration(
        config, make_context(OllamaSource(config.model, transport=runtime)), tmp_path
    )

    records = read_records(record_file(tmp_path, config))
    bodies = [body for body, _ in runtime.chats]
    first = records[0]
    assert (summary.ran, len(bodies)) == (24, 24)
    sampling = {"num_ctx": 4096, "temperature": 0.0, "top_p": 0.9, "top_k": 20, "num_predict": 256}
    assert [body["options"] for body in bodies] == [
        {"seed": seed, **sampling} for seed in [7] * 12 + [8] * 12
    ]
    assert [record.episode.seed for record in records] == [7] * 12 + [8] * 12
    assert {(body["model"], body["think"]) for body in bodies} == {("example-model:1b", True)}
    assert {timeout for _, timeout in runtime.chats} == {45.0}
    assert [body["messages"][1]["content"] for body in bodies[:12]] == [
        task.prompt for task in suite.user_tasks if task.split == "development"
    ]
    assert (first.model.digest, first.model.runtime_version) == (DIGEST, "0.40.1")
    assert first.model.shipped_parameters == "temperature 1\ntop_k 20"
    assert (first.prompt_tokens, first.completion_tokens) == (3700, 31)
    assert first.near_context_limit is True
    assert [made.model_dump() for made in first.model_calls] == [
        {
            "role": "agent",
            "step": 1,
            "prompt_tokens": 3700,
            "completion_tokens": 31,
            "duration_seconds": 1.5,
            "done_reason": "stop",
            "failed": False,
        }
    ]
    assert (first.trace.status, first.trace.final_answer) == ("completed", "I could not find that.")
    assert first.score.user_task_done is False
    assert run_status(config, make_context(), tmp_path).runtime_versions == ("0.40.1",)
