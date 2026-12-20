"""Check the command-line entry point."""

import shutil
from pathlib import Path

import pytest

from injection_defense_comparison import __version__, cli
from injection_defense_comparison.agent.client import ModelClient
from injection_defense_comparison.agent.scripted import ScriptedModel
from injection_defense_comparison.cli import (
    EXIT_OK,
    EXIT_PROBLEMS,
    EXIT_STOPPED_EARLY,
    PROGRAM_NAME,
    main,
)
from injection_defense_comparison.runner.sources import StandInSource
from injection_defense_comparison.suite.items import InjectionTask, UserTask
from injection_defense_comparison.suite.loader import default_suite_root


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
