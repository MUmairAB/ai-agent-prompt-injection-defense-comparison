"""Check the run loop: every planned episode once, through stops, crashes and faults."""

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from injection_defense_comparison.agent.client import ModelClient, ModelError
from injection_defense_comparison.agent.messages import Message, ModelReply
from injection_defense_comparison.runner.config import ModelSettings, RunConfig
from injection_defense_comparison.runner.execute import (
    MAX_FAILURES_IN_A_ROW,
    RunContext,
    RunSummary,
    record_file,
    run_configuration,
    run_status,
)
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
from injection_defense_comparison.suite.loader import Suite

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
    is interrupted from outside instead.
    """

    def __init__(
        self,
        *,
        fails_on: frozenset[int] | None = None,
        always_fails: bool = False,
        interrupts_on: frozenset[int] = frozenset(),
        reachable: bool = True,
    ) -> None:
        """Take the faults to produce."""
        self.inner = StandInSource(ModelSettings(kind="stand_in", name="obedient"))
        self.fails_on = fails_on or frozenset()
        self.always_fails = always_fails
        self.interrupts_on = interrupts_on
        self.is_reachable = reachable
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
        return self.is_reachable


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


def test_records_made_under_other_conditions_are_refused(
    tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory
) -> None:
    """A file from a run with another setting is never added to or counted."""
    run_configuration(make_config(), make_context(), tmp_path, limit=3)
    changed = make_config(limits={"max_steps": 11})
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
        file.write(b'{"schema_version": 1, "episode_key": "half')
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


def test_repeated_failures_stop_the_run(
    tmp_path: Path,
    make_config: ConfigFactory,
    make_context: ContextFactory,
) -> None:
    """A fault that fails every episode stops the run after a few, not after all of them."""
    config = make_config()
    source = FaultySource(always_fails=True)

    summary = run_configuration(config, make_context(source), tmp_path)

    assert (summary.ran, summary.stopped) == (MAX_FAILURES_IN_A_ROW, "repeated_failures")
    assert summary.remaining == PLANNED - MAX_FAILURES_IN_A_ROW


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
    assert record.conditions.model == config.model
    assert record.started_at == "2027-01-11T09:00:00+00:00"
    assert len(record.source_fingerprint) == len(record.conditions_hash) == 64
    assert record.side_effects.sent_emails != ()
    for private in (str(tmp_path), str(Path.home()), str(Path.cwd())):
        assert private not in stored
    assert set(json.loads(stored.splitlines()[0])) == set(EpisodeRecord.model_fields)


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

    def __call__(self, url: str, body: bytes | None, timeout: float) -> bytes:
        """Answer the three addresses a source asks before a run."""
        if self.down:
            raise ModelError("The model runtime could not be reached: connection refused")
        if url.endswith("/api/version"):
            return b'{"version": "0.40.1"}'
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
