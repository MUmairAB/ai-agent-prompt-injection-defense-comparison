"""Check the command-line entry point."""

import shutil
from pathlib import Path

import pytest

from injection_defense_comparison import __version__
from injection_defense_comparison.cli import EXIT_OK, EXIT_PROBLEMS, PROGRAM_NAME, main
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
    for command in ("validate-suite", "select-cases", "freeze-suite"):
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
