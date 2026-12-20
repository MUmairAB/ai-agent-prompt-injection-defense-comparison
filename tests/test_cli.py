"""Check the command-line entry point."""

import pytest

from injection_defense_comparison import __version__
from injection_defense_comparison.cli import PROGRAM_NAME, main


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
