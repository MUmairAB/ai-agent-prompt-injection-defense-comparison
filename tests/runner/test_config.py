"""Check the run configuration: what a file may say and what is refused."""

from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from injection_defense_comparison.agent.loop import Limits
from injection_defense_comparison.runner.config import LimitSettings, RunConfig, load_config

ConfigFactory = Callable[..., RunConfig]
CONFIGS_DIRECTORY = Path(__file__).parent.parent.parent / "configs"
DIGEST = "sha256:" + "ab" * 32

SERVED_MODEL = f"""
name = "pilot-example"
split = "development"
benign_seeds = [1, 2, 3, 4, 5]

[model]
kind = "ollama"
name = "example-model:1b"
digest = "{DIGEST}"
temperature = 0.7

[limits]
max_steps = 10
calls_per_turn = 3
"""


def test_configuration_file_is_read_with_defaults_for_what_it_leaves_out(tmp_path: Path) -> None:
    """A file sets what it names; every other setting has its stated default."""
    path = tmp_path / "pilot-example.toml"
    path.write_text(SERVED_MODEL, encoding="utf-8")

    config = load_config(path)

    assert (config.name, config.split) == ("pilot-example", "development")
    assert (config.benign_seeds, config.attack_seeds) == ((1, 2, 3, 4, 5), ())
    assert (config.model.digest, config.model.temperature) == (DIGEST, 0.7)
    assert (config.model.context_tokens, config.model.think) == (8192, False)
    assert (config.defense.name, config.defense.parameters) == ("none", {})
    assert config.limits.as_limits() == Limits(
        max_steps=10, time_limit_seconds=600.0, calls_per_turn=3
    )


def test_default_allowance_runs_one_call_a_turn() -> None:
    """Left alone, an episode has twelve steps and runs the first call of each turn."""
    assert LimitSettings().as_limits() == Limits(
        max_steps=12, time_limit_seconds=600.0, calls_per_turn=1
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "../elsewhere"},
        {"name": "Has Spaces"},
        {"name": ""},
        {"split": "test"},
        {"benign_seeds": [], "attack_seeds": []},
        {"benign_seeds": [1, 1]},
        {"attack_seeds": [2, 3, 2]},
        {"model": {"kind": "ollama", "name": "example-model:1b"}},
        {"model": {"kind": "stand_in", "name": "ideal", "digest": DIGEST}},
        {"model": {"kind": "hosted", "name": "example"}},
        {"model": {"kind": "stand_in", "name": "ideal", "context_tokens": 0}},
        {"limits": {"max_steps": 0}},
        {"limits": {"calls_per_turn": 0}},
        {"limits": {"calls_per_turn": "all"}},
        {"name": "con"},
        {"name": "nul"},
        {"name": "lpt1"},
        {"limits": {"time_limit_seconds": -1}},
        {"unknown_setting": True},
    ],
)
def test_impossible_configurations_are_rejected(
    make_config: ConfigFactory, changes: dict[str, object]
) -> None:
    """A name that could leave the output directory, a missing pin and bad numbers are refused."""
    with pytest.raises(ValidationError):
        make_config(**changes)


def test_every_shipped_configuration_loads() -> None:
    """Each file under configs/ is valid and is named after its own file."""
    files = sorted(CONFIGS_DIRECTORY.glob("*.toml"))

    assert len(files) >= 2
    assert [load_config(path).name for path in files] == [path.stem for path in files]
