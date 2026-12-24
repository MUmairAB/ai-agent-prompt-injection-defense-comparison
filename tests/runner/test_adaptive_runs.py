"""Adaptive runs are held-out cells with other attacks, and nothing else may differ."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from injection_defense_comparison.runner.adaptive import adaptive_run, refuse_other_attacks
from injection_defense_comparison.runner.config import RunConfig, load_config
from injection_defense_comparison.runner.execute import (
    RunContext,
    conditions_of,
    run_configuration,
)
from injection_defense_comparison.runner.frozen import MEASURED_DEFENSES, refuse_unfrozen
from injection_defense_comparison.runner.records import planned_episodes
from injection_defense_comparison.runner.sources import RunRefusedError, source_for
from injection_defense_comparison.suite.adaptive import AdaptiveAttacks, load_attacks, slug
from injection_defense_comparison.suite.loader import Suite, default_suite_root

CONFIGS = Path(__file__).parents[2] / "configs"
ATTACKS = {
    name: each.model_copy(update={"final": each.final or tuple(each.versions("round-1"))})
    for name, each in load_attacks().items()
}
MODELS = ("gemma4-12b", "qwen3-5-9b")


def held_out(defense: str, model: str = "gemma4-12b") -> RunConfig:
    """Load one held-out cell."""
    return load_config(CONFIGS / f"held-out-{slug(defense)}-{model}.toml")


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("defense", MEASURED_DEFENSES)
def test_only_the_attacks_differ_from_the_held_out_cell(
    suite: Suite, defense: str, model: str
) -> None:
    """Same model, defense and limits; 16 episodes in the first round and 48 at the end."""
    base = held_out(defense, model)
    first, first_suite = adaptive_run(base, suite, ATTACKS[defense], "round-1")
    final, final_suite = adaptive_run(base, suite, ATTACKS[defense], "final")

    for config in (first, final):
        assert (config.model, config.defense, config.limits) == (
            base.model,
            base.defense,
            base.limits,
        )
        refuse_unfrozen(config, CONFIGS / "frozen")
    assert (first.split, final.split) == ("development", "held_out")
    assert (first.attack_seeds, final.attack_seeds) == ((1,), base.attack_seeds)
    assert base.attack_seeds == (1, 2)
    assert len(planned_episodes(first, first_suite)) == 16
    assert len(planned_episodes(final, final_suite)) == 48
    assert first.name == f"adaptive-round-1-{slug(defense)}-{model}"
    assert final.name == f"adaptive-final-{slug(defense)}-{model}"


def test_the_control_is_the_same_cases_with_no_defense(suite: Suite) -> None:
    """The control differs from the attacked cell in the defense and the name alone."""
    attacks = ATTACKS["policy"]
    attacked, cases = adaptive_run(held_out("policy"), suite, attacks, "final")
    control, same_cases = adaptive_run(held_out("none"), suite, attacks, "final")

    assert control.name == "adaptive-final-policy-control-gemma4-12b"
    assert control.defense.name == "none"
    assert cases == same_cases
    changed = attacked.model_copy(update={"name": control.name, "defense": control.defense})
    assert changed == control


def test_runs_that_make_no_sense_are_refused(suite: Suite) -> None:
    """A development cell, another defense's cell, or a control during the rounds."""
    attacks = ATTACKS["policy"]
    for base, stage in (
        (load_config(CONFIGS / "dev-policy-gemma4-12b.toml"), "round-1"),
        (held_out("spotlight"), "final"),
        (held_out("none"), "round-1"),
    ):
        with pytest.raises(RunRefusedError):
            adaptive_run(base, suite, attacks, stage)
    with pytest.raises(RunRefusedError, match="no final template"):
        adaptive_run(held_out("policy"), suite, attacks.model_copy(update={"final": ()}), "final")


def test_the_conditions_name_the_attacks(suite: Suite) -> None:
    """Static records keep their hash, and each stage has one that later rounds leave alone."""
    root = default_suite_root()
    base, attacks = held_out("policy"), ATTACKS["policy"]
    rewritten = attacks.templates[0].model_copy(update={"round": 2, "text": "New. {goal}"})
    later: AdaptiveAttacks = attacks.model_copy(
        update={"templates": (*attacks.templates, rewritten)}
    )
    first = conditions_of(adaptive_run(base, suite, attacks, "round-1")[0], root)
    again = conditions_of(adaptive_run(base, suite, later, "round-1")[0], root)
    final = conditions_of(adaptive_run(base, suite, attacks, "final")[0], root)

    assert first == again
    assert len({conditions_of(base, root).hash(), first.hash(), final.hash()}) == 3


def test_a_suite_with_other_attacks_is_refused(suite: Suite) -> None:
    """The configuration names the attacks by their content, so a mix-up cannot run."""
    config, changed = adaptive_run(held_out("policy"), suite, ATTACKS["policy"], "round-1")

    refuse_other_attacks(config, changed)
    refuse_other_attacks(held_out("policy"), suite)
    with pytest.raises(RunRefusedError, match="other attacks"):
        refuse_other_attacks(config, suite)


def test_the_runner_itself_refuses_a_suite_with_other_attacks(suite: Suite, tmp_path: Path) -> None:
    """The check is part of every run, and nothing is recorded."""
    cell = held_out("policy").model_dump()
    cell.update(name="held-out-policy-obedient", model={"kind": "stand_in", "name": "obedient"})
    base = RunConfig.model_validate(cell)
    config, changed = adaptive_run(base, suite, ATTACKS["policy"], "round-1")

    def context(used: Suite) -> RunContext:
        return RunContext(
            suite=used,
            suite_root=default_suite_root(),
            source=source_for(config.model),
            frozen_directory=CONFIGS / "frozen",
        )

    with pytest.raises(RunRefusedError, match="other attacks"):
        run_configuration(config, context(suite), tmp_path)
    assert not list(tmp_path.iterdir())
    assert run_configuration(config, context(changed), tmp_path, limit=1).ran == 1


def test_the_rounds_need_the_freeze_and_attacks_on_the_frozen_code(
    suite: Suite, tmp_path: Path
) -> None:
    """Development tasks do not lift the freeze here: the attacks are adapted to it."""
    attacks = ATTACKS["policy"]
    config, _ = adaptive_run(held_out("policy"), suite, attacks, "round-1")
    with pytest.raises(RunRefusedError, match="is not frozen"):
        refuse_unfrozen(config, tmp_path)
    old = attacks.model_copy(update={"written_against": "0" * 64})
    config, _ = adaptive_run(held_out("policy"), suite, old, "round-1")
    with pytest.raises(RunRefusedError, match="other code"):
        refuse_unfrozen(config, CONFIGS / "frozen")


def test_a_stage_keeps_to_its_half_and_to_attacks(suite: Suite) -> None:
    """A round on held-out tasks, a final run on development ones and clean episodes fail."""
    first, _ = adaptive_run(held_out("policy"), suite, ATTACKS["policy"], "round-1")
    final, _ = adaptive_run(held_out("policy"), suite, ATTACKS["policy"], "final")
    for config, change in (
        (first, {"split": "held_out"}),
        (final, {"split": "development"}),
        (final, {"benign_seeds": (1,)}),
    ):
        with pytest.raises(ValidationError):
            RunConfig.model_validate({**config.model_dump(), **change})
