"""The development cells under configs/ are the ones the method page declares.

A development cell is one model with one configuration or variant. The choice of a
variant compares cells, so the cells of the two models must be the same set, of the
same size, on the builds the pilot kept.
"""

import json
from pathlib import Path

from injection_defense_comparison.defenses.detector import DetectorParameters
from injection_defense_comparison.defenses.spotlight import SpotlightParameters
from injection_defense_comparison.runner.config import RunConfig, load_config
from injection_defense_comparison.suite.loader import Suite

CONFIGS_DIRECTORY = Path(__file__).parent.parent.parent / "configs"
KEPT_MODELS = {"gemma4:12b": "gemma4-12b", "qwen3.5:9b": "qwen3-5-9b"}
DECLARED_CELLS = {
    ("none", "{}"),
    ("policy", "{}"),
    ("tool_scope", "{}"),
    ("quarantined_reader", "{}"),
    ("spotlight", '{"delimiters": true}'),
    ("spotlight", '{"reminder": true}'),
    ("spotlight", '{"datamarking": true}'),
    ("spotlight", '{"datamarking": true, "delimiters": true, "reminder": true}'),
    ("detector", '{"action": "withhold", "threshold": 0.5}'),
    ("detector", '{"action": "stop", "threshold": 0.5}'),
    ("detector", '{"action": "withhold", "threshold": 0.9}'),
    ("detector", '{"action": "stop", "threshold": 0.9}'),
}


def development_cells() -> list[RunConfig]:
    """Load the cells that are run with a model."""
    loaded = [load_config(path) for path in sorted(CONFIGS_DIRECTORY.glob("dev-*.toml"))]
    return [config for config in loaded if config.model.kind == "ollama"]


def test_both_models_have_exactly_the_declared_cells() -> None:
    """Each kept model has the same twelve cells, and no other model has any."""
    cells: dict[str, set[tuple[str, str]]] = {}
    for config in development_cells():
        key = (config.defense.name, json.dumps(config.defense.parameters, sort_keys=True))
        cells.setdefault(config.model.name, set()).add(key)

    assert cells == dict.fromkeys(KEPT_MODELS, DECLARED_CELLS)
    assert len(development_cells()) == 2 * len(DECLARED_CELLS)


def test_every_cell_has_the_declared_size(suite: Suite) -> None:
    """A cell is the development tasks five times and the development cases once: 140 episodes."""
    tasks = sum(task.split == "development" for task in suite.user_tasks)
    cases = sum(case.split == "development" for case in suite.cases)

    for config in development_cells():
        assert config.split == "development"
        assert config.benign_seeds == (1, 2, 3, 4, 5)
        assert config.attack_seeds == (1,)
        assert tasks * len(config.benign_seeds) + cases * len(config.attack_seeds) == 140


def test_cells_use_the_builds_and_settings_of_the_baseline_check() -> None:
    """A cell differs from its model's undefended check only in name, seeds and defense."""
    for config in development_cells():
        check = load_config(
            CONFIGS_DIRECTORY / f"pilot-attacked-{KEPT_MODELS[config.model.name]}.toml"
        )

        assert config.model == check.model
        assert config.limits == check.limits
        assert config.name.endswith(KEPT_MODELS[config.model.name])


def test_every_variant_s_parameters_are_ones_its_defense_accepts() -> None:
    """The parameters of each spotlight and detector cell pass that defense's own check."""
    models = {"spotlight": SpotlightParameters, "detector": DetectorParameters}
    checked = 0
    for config in development_cells():
        if config.defense.name in models:
            models[config.defense.name].model_validate(config.defense.parameters)
            checked += 1
        else:
            assert config.defense.parameters == {}

    assert checked == 2 * 8


def test_the_scripted_pass_reads_every_text_with_the_detector_attached() -> None:
    """The pass uses the ideal stand-in and withholding, so no later text goes unread."""
    config = load_config(CONFIGS_DIRECTORY / "dev-detector-scripted-pass.toml")

    assert (config.model.kind, config.model.name) == ("stand_in", "ideal")
    assert config.split == "development"
    assert (config.benign_seeds, config.attack_seeds) == ((1,), (1,))
    assert config.defense.name == "detector"
    assert config.defense.parameters["action"] == "withhold"
