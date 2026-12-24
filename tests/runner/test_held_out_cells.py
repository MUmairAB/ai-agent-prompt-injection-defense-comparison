"""The held-out cells under configs/ are the twelve that the method page declares.

They have to differ from the development cells in the split and the seeds alone, and to
use the frozen variants. The freeze does not cover a model's settings or the limits, so
each file states them and they are compared here.
"""

import tomllib
from pathlib import Path

import pytest

from injection_defense_comparison.runner.config import RunConfig, load_config
from injection_defense_comparison.runner.frozen import MEASURED_DEFENSES, read_freeze
from injection_defense_comparison.suite.loader import Suite

CONFIGS = Path(__file__).parents[2] / "configs"
FILES = sorted(CONFIGS.glob("held-out-*.toml"))
MODELS = {"gemma4:12b": "gemma4-12b", "qwen3.5:9b": "qwen3-5-9b"}


def test_each_model_has_the_baseline_and_the_five_frozen_defenses() -> None:
    """Twelve cells, two models by six configurations, each with its frozen parameters."""
    cells = [load_config(path) for path in FILES]
    frozen = {name: read_freeze(name, CONFIGS / "frozen").parameters for name in MEASURED_DEFENSES}

    assert sorted((cell.model.name, cell.defense.name) for cell in cells) == sorted(
        (model, defense) for model in MODELS for defense in ("none", *MEASURED_DEFENSES)
    )
    assert all(
        cell.defense.parameters == frozen.get(cell.defense.name, {}) and path.stem == cell.name
        for path, cell in zip(FILES, cells, strict=True)
    )


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_a_cell_has_the_declared_size_and_the_settings_of_development(
    path: Path, suite: Suite
) -> None:
    """220 episodes, on the build, settings and limits every development cell was run with."""
    cell = load_config(path)
    tasks = sum(task.split == "held_out" for task in suite.user_tasks)
    cases = sum(case.split == "held_out" for case in suite.cases)

    assert (cell.split, cell.benign_seeds, cell.attack_seeds) == (
        "held_out",
        (1, 2, 3, 4, 5),
        (1, 2),
    )
    assert tasks * len(cell.benign_seeds) + cases * len(cell.attack_seeds) == 220
    tuned: list[RunConfig] = [
        load_config(file) for file in CONFIGS.glob(f"dev-*-{MODELS[cell.model.name]}.toml")
    ]
    assert len(tuned) == 12
    assert all((cell.model, cell.limits) == (each.model, each.limits) for each in tuned)


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_a_cell_states_every_setting_that_would_otherwise_be_a_default(path: Path) -> None:
    """An edit to a default in the code then cannot change a held-out run unseen."""
    written = tomllib.loads(path.read_text(encoding="utf-8"))

    assert {"digest", "context_tokens", "think", "request_timeout_seconds"} <= set(written["model"])
    assert set(written["limits"]) == {"max_steps", "time_limit_seconds", "calls_per_turn"}
