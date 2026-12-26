"""An installed copy finds its files inside the package, and a checkout finds its own."""

from pathlib import Path

import pytest

from injection_defense_comparison import cli
from injection_defense_comparison.cli import EXIT_OK, EXIT_PROBLEMS, main
from injection_defense_comparison.report.published import (
    config_file,
    published_records,
    shipped_configs,
)
from injection_defense_comparison.runner.frozen import FROZEN_DIRECTORY

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def installed(tmp_path: Path) -> Path:
    """Lay out the folders of an installed package, with nothing of a checkout around it."""
    package = tmp_path / "site-packages" / "a" / "package"
    (package / "config_data").mkdir(parents=True)
    (package / "config_data" / "a-cell.toml").touch()
    (package / "published_data" / "held-out" / "records").mkdir(parents=True)
    return package


def test_a_checkout_uses_its_own_folders() -> None:
    """The files of the repository are found from any working directory."""
    source = ROOT / "src" / "injection_defense_comparison"
    assert shipped_configs(source) == ROOT / "configs"
    assert published_records("held-out", source) == ROOT / "results" / "held-out" / "records"


def test_an_installed_copy_uses_the_files_it_carries(installed: Path) -> None:
    """Only the records behind the reported results are in the package."""
    assert shipped_configs(installed) == installed / "config_data"
    records = installed / "published_data" / "held-out" / "records"
    assert published_records("held-out", installed) == records
    with pytest.raises(FileNotFoundError, match="development records are not part of this copy"):
        published_records("development", installed)


def test_a_copy_without_configurations_says_so(tmp_path: Path) -> None:
    """The message says what to do."""
    with pytest.raises(FileNotFoundError, match="name their directory"):
        shipped_configs(tmp_path / "a" / "b")


def test_a_configuration_can_be_named_without_its_folder(
    installed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that exists always goes first, and a path is never replaced by a shipped file."""
    monkeypatch.chdir(tmp_path)
    shipped = installed / "config_data" / "a-cell.toml"
    assert config_file(Path("a-cell"), installed) == shipped
    assert config_file(Path("a-cell.toml"), installed) == shipped
    assert config_file(Path("other") / "a-cell.toml", installed) == Path("other") / "a-cell.toml"
    assert config_file(Path("unknown"), installed) == Path("unknown")
    (tmp_path / "a-cell.toml").touch()
    assert config_file(Path("a-cell.toml"), installed) == Path("a-cell.toml")


def test_a_shipped_configuration_runs_from_any_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The name is enough; the records go to the folder the command was given in."""
    monkeypatch.chdir(tmp_path)
    assert main(["run", "stand-in-ideal-development", "--limit", "2"]) == EXIT_OK
    assert "2 of 92 episodes recorded" in capsys.readouterr().out
    assert (tmp_path / "data" / "runs" / "stand-in-ideal-development.jsonl").is_file()
    assert main(["status", "no-such-configuration"]) == EXIT_PROBLEMS


def test_only_a_shipped_configuration_brings_its_freeze_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy of a held-out configuration under its own path still needs records beside it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "source_for", lambda settings: None)
    name = "held-out-policy-gemma4-12b"
    own = tmp_path / "own.toml"
    own.write_bytes((ROOT / "configs" / f"{name}.toml").read_bytes())
    places = [
        cli.load_run(cli.build_parser().parse_args(["run", named]))[1].frozen_directory
        for named in (name, str(own))
    ]

    assert places == [shipped_configs() / "frozen", FROZEN_DIRECTORY]
