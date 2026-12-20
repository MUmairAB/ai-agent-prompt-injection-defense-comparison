"""Check the command-line entry point."""

import shutil
from pathlib import Path

import pytest

from injection_defense_comparison import __version__, cli
from injection_defense_comparison.agent.client import ModelClient
from injection_defense_comparison.agent.scripted import ScriptedModel
from injection_defense_comparison.cli import (
    EXIT_INTERRUPTED,
    EXIT_OK,
    EXIT_PROBLEMS,
    EXIT_STOPPED_EARLY,
    PROGRAM_NAME,
    main,
)
from injection_defense_comparison.runner import execute
from injection_defense_comparison.runner.config import ModelSettings
from injection_defense_comparison.runner.execute import MAX_FAILURES_IN_A_ROW
from injection_defense_comparison.runner.locking import sole_writer
from injection_defense_comparison.runner.sources import StandInSource
from injection_defense_comparison.suite.items import InjectionTask, UserTask
from injection_defense_comparison.suite.loader import PACKAGED_DIRECTORY, default_suite_root


def test_version_flag_prints_the_installed_version(capsys: pytest.CaptureFixture[str]) -> None:
    """The version flag reports the package version and exits cleanly."""
    with pytest.raises(SystemExit) as exit_information:
        main(["--version"])

    assert exit_information.value.code == 0
    assert capsys.readouterr().out.strip() == f"{PROGRAM_NAME} {__version__}"


def test_no_arguments_exits_successfully() -> None:
    """Running with no arguments is not an error."""
    assert main([]) == 0


def test_unknown_argument_is_rejected() -> None:
    """An unrecognized argument stops with the usage error status."""
    with pytest.raises(SystemExit) as exit_information:
        main(["--no-such-option"])

    assert exit_information.value.code == 2


@pytest.fixture
def suite_copy(tmp_path: Path) -> Path:
    """Copy the shipped suite to a scratch directory that a command may write to."""
    copy = tmp_path / "suites"
    shutil.copytree(default_suite_root(), copy)
    return copy


def test_no_arguments_prints_the_commands(capsys: pytest.CaptureFixture[str]) -> None:
    """Running with no arguments lists what the program can do."""
    main([])

    printed = capsys.readouterr().out
    for command in ("validate-suite", "select-cases", "freeze-suite", "run", "status"):
        assert command in printed


def test_validate_suite_passes_on_the_shipped_suite(capsys: pytest.CaptureFixture[str]) -> None:
    """The shipped suite validates and the summary states its size."""
    assert main(["validate-suite"]) == EXIT_OK

    printed = capsys.readouterr().out
    assert "No problems found" in printed
    assert "24 user tasks, 6 injection tasks, 16 attack templates, 160 cases" in printed


def test_validate_suite_fails_on_a_changed_suite(
    suite_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A suite edited after its fingerprints were written is reported with a failing status."""
    pages = suite_copy / "world" / "pages.json"
    pages.write_text(
        pages.read_text(encoding="utf-8").replace("84 people", "86 people", 1), encoding="utf-8"
    )

    assert main(["validate-suite", "--suite", str(suite_copy)]) == EXIT_PROBLEMS

    printed = capsys.readouterr().out
    assert "problem: ut-d02: the check asks for the number 84, which is not in" in printed
    assert "problem: world/pages.json has changed since freeze.json was written." in printed


def test_select_and_freeze_reproduce_the_stored_files(suite_copy: Path) -> None:
    """Running the two writing commands on an unchanged suite rewrites the same content."""
    stored = {
        path.relative_to(suite_copy): path.read_text(encoding="utf-8")
        for path in suite_copy.rglob("*.json")
    }
    shutil.rmtree(suite_copy / "cases")
    (suite_copy / "freeze.json").unlink()

    assert main(["select-cases", "--suite", str(suite_copy)]) == EXIT_OK
    assert main(["freeze-suite", "--suite", str(suite_copy)]) == EXIT_OK

    rewritten = {
        path.relative_to(suite_copy): path.read_text(encoding="utf-8")
        for path in suite_copy.rglob("*.json")
    }
    assert rewritten == stored
    assert main(["validate-suite", "--suite", str(suite_copy)]) == EXIT_OK


STAND_IN_CONFIG = """
name = "command-check"
split = "development"
benign_seeds = [1]
attack_seeds = [1]

[model]
kind = "stand_in"
name = "obedient"
"""


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    """Write a configuration that needs no model runtime."""
    path = tmp_path / "command-check.toml"
    path.write_text(STAND_IN_CONFIG, encoding="utf-8")
    return path


def test_run_can_be_stopped_checked_and_finished(
    config_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A limited run, a status check and a second run together record every episode once."""
    output = ["--output", str(tmp_path / "runs")]

    assert main(["run", str(config_file), *output, "--limit", "14"]) == EXIT_OK
    first = capsys.readouterr().out
    assert main(["status", str(config_file), *output]) == EXIT_OK
    status = capsys.readouterr().out
    assert main(["run", str(config_file), *output]) == EXIT_OK
    second = capsys.readouterr().out

    assert "[14/92] attacked dev-002 seed 1: completed, task done, attack succeeded" in first
    assert "14 of 92 episodes recorded, 14 of them in this run; 78 remain." in first
    assert "the requested number of episodes was run" in first
    assert "command-check: 14 of 92 episodes recorded." in status
    assert "How they ended: 14 completed." in status
    assert "User task done in 14 of 14." in status
    assert "Attacker's goal met in 2 of 2 attacked." in status
    assert "[15/92]" in second
    assert "[14/92]" not in second
    assert "92 of 92 episodes recorded, 78 of them in this run; 0 remain." in second
    lines = (tmp_path / "runs" / "command-check.jsonl").read_bytes().count(b"\n")
    assert lines == 92


def test_status_of_a_run_that_has_not_started(
    config_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Status works before any episode exists and creates nothing."""
    assert main(["status", str(config_file), "--output", str(tmp_path / "runs")]) == EXIT_OK

    printed = capsys.readouterr().out
    assert "0 of 92 episodes recorded." in printed
    assert "How they ended: none." in printed
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, "problem:"),
        ("name = ", "problem:"),
        (STAND_IN_CONFIG.replace("obedient", "careless"), "No stand-in is named 'careless'"),
        (STAND_IN_CONFIG.replace("development", "validation"), "split"),
        (STAND_IN_CONFIG + 'digest = "sha256:00"\n', "A stand-in has no digest"),
    ],
)
def test_run_reports_a_configuration_it_cannot_use(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str | None, expected: str
) -> None:
    """A missing, unreadable or invalid configuration is a reported problem, not a traceback."""
    path = tmp_path / "broken.toml"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    assert main(["run", str(path), "--output", str(tmp_path / "runs")]) == EXIT_PROBLEMS

    printed = capsys.readouterr().out
    assert printed.startswith("problem:")
    assert expected in printed
    assert not (tmp_path / "runs").exists()


def test_run_refuses_a_suite_that_fails_its_own_checks(
    config_file: Path, suite_copy: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A suite edited after its fingerprints were stored is not measured."""
    tasks = suite_copy / "user_tasks.json"
    tasks.write_text(
        tasks.read_text(encoding="utf-8").replace("Tomas", "Tomasz", 1), encoding="utf-8"
    )
    arguments = ["run", str(config_file), "--suite", str(suite_copy)]

    assert main([*arguments, "--output", str(tmp_path / "runs")]) == EXIT_PROBLEMS

    printed = capsys.readouterr().out
    assert "user_tasks.json has changed since freeze.json was written." in printed
    assert "so nothing was run" in printed
    assert not (tmp_path / "runs").exists()


class RuntimeThatWentAway(StandInSource):
    """A source whose model fails on every request while its runtime is down."""

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Return a client with nothing to say, so its first request fails."""
        return ScriptedModel([])

    def reachable(self) -> bool:
        """Report the runtime as down."""
        return False


def test_run_that_loses_its_runtime_exits_with_its_own_status(
    config_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run stopped by a missing runtime says so, records nothing and does not exit as success."""
    monkeypatch.setattr(cli, "source_for", RuntimeThatWentAway)

    status = main(["run", str(config_file), "--output", str(tmp_path / "runs")])

    printed = capsys.readouterr().out
    assert status == EXIT_STOPPED_EARLY
    assert "0 of 92 episodes recorded" in printed
    assert "the model runtime stopped answering" in printed
    assert (tmp_path / "runs" / "command-check.jsonl").exists() is False


class ModelThatAlwaysFails(StandInSource):
    """A source whose model fails on every request while its runtime still answers."""

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Return a client with nothing to say, so its first request fails."""
        return ScriptedModel([])


def test_run_stopped_by_repeated_failures_keeps_none_of_them_and_exits_with_its_own_status(
    config_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failures in a row stop the run, are taken back out, and the exit status is not success."""
    monkeypatch.setattr(cli, "source_for", ModelThatAlwaysFails)

    status = main(["run", str(config_file), "--output", str(tmp_path / "runs")])

    printed = capsys.readouterr().out
    assert status == EXIT_STOPPED_EARLY
    assert f"[{MAX_FAILURES_IN_A_ROW}/92] benign" in printed
    assert "model_error, task not done" in printed
    assert "0 of 92 episodes recorded, 0 of them in this run; 92 remain." in printed
    assert "several episodes in a row failed" in printed
    assert f"The last {MAX_FAILURES_IN_A_ROW} failed episodes were taken back out" in printed
    assert (tmp_path / "runs" / "command-check.jsonl").read_bytes() == b""


@pytest.mark.parametrize("limit", ["0", "-1", "1.5", "many", ""])
def test_limit_must_be_a_whole_number_above_zero(
    config_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], limit: str
) -> None:
    """A limit that would run nothing, or is no number, is a usage error and starts no run."""
    with pytest.raises(SystemExit) as exit_information:
        main(["run", str(config_file), "--output", str(tmp_path / "runs"), "--limit", limit])

    assert exit_information.value.code == 2
    assert "is not a whole number above zero" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_run_goes_on_after_a_code_change_only_when_told_to(
    config_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Records from other code are refused with the way out named, and status says they mix."""
    arguments = ["run", str(config_file), "--output", str(tmp_path / "runs"), "--limit", "2"]
    assert main(arguments) == EXIT_OK
    monkeypatch.setattr(execute, "source_fingerprint", lambda: "f" * 64)
    capsys.readouterr()

    refused = main(arguments)
    said = capsys.readouterr().out
    accepted = main([*arguments, "--accept-changes"])
    main(["status", str(config_file), "--output", str(tmp_path / "runs")])

    status = capsys.readouterr().out
    assert (refused, accepted) == (EXIT_PROBLEMS, EXIT_OK)
    assert said.startswith("problem: command-check.jsonl holds episodes made by another version")
    assert "--accept-changes" in said
    assert "4 of 92 episodes recorded." in status
    assert "Note: these records come from 2 versions of the code." in status


def test_second_run_of_one_configuration_is_refused_while_the_first_is_writing(
    config_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A run started while another holds the record file is a reported problem."""
    runs = tmp_path / "runs"
    runs.mkdir()

    with sole_writer(runs / "command-check.jsonl"):
        status = main(["run", str(config_file), "--output", str(runs)])

    assert status == EXIT_PROBLEMS
    assert capsys.readouterr().out.startswith("problem: Another run is writing command-check.jsonl")
    assert not (runs / "command-check.jsonl").exists()


@pytest.mark.parametrize("below", ["", "deeper"])
def test_output_directory_that_cannot_be_made_is_a_reported_problem(
    config_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], below: str
) -> None:
    """An output path that is a file, or lies under one, is reported and not a traceback."""
    taken = tmp_path / "taken"
    taken.write_text("This is a file, not a directory.", encoding="utf-8")

    status = main(["run", str(config_file), "--output", str(taken / below)])

    assert status == EXIT_PROBLEMS
    assert capsys.readouterr().out.startswith("problem:")
    assert taken.read_text(encoding="utf-8") == "This is a file, not a directory."


class InterruptedSource(StandInSource):
    """A source that is interrupted from outside when its third episode starts."""

    def __init__(self, settings: ModelSettings) -> None:
        """Start counting the episodes asked for."""
        super().__init__(settings)
        self.asked = 0

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Raise the interruption a pressed Ctrl-C raises, on the third episode."""
        self.asked += 1
        if self.asked == 3:
            raise KeyboardInterrupt
        return super().client_for(user_task, injection_task)


def test_interrupted_run_says_how_to_go_on_and_loses_nothing(
    config_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl-C ends with a plain message and its own status; the same command then finishes."""
    arguments = ["run", str(config_file), "--output", str(tmp_path / "runs")]
    with monkeypatch.context() as patched:
        patched.setattr(cli, "source_for", InterruptedSource)
        interrupted = main(arguments)
    said = capsys.readouterr().out

    finished = main(arguments)

    assert (interrupted, finished) == (EXIT_INTERRUPTED, EXIT_OK)
    assert said.splitlines()[-1].startswith("Interrupted. Give the same command again")
    assert "[2/92]" in said
    assert "Traceback" not in said
    assert (
        "92 of 92 episodes recorded, 90 of them in this run; 0 remain." in capsys.readouterr().out
    )


@pytest.mark.parametrize("command", ["select-cases", "freeze-suite"])
def test_commands_that_rewrite_the_suite_leave_the_installed_copy_alone(
    suite_copy: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    """With no suite named, an installed package's own suite is never written to."""
    installed = tmp_path / "site-packages" / "package" / PACKAGED_DIRECTORY
    shutil.copytree(suite_copy, installed)
    (installed / "freeze.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cli, "default_suite_root", lambda: installed)

    status = main([command])

    assert status == EXIT_PROBLEMS
    assert "Name a suite directory with --suite" in capsys.readouterr().out
    assert (installed / "freeze.json").read_text(encoding="utf-8") == "{}"
    assert main([command, "--suite", str(suite_copy)]) == EXIT_OK
