"""Derive the runs of the adaptive round from the held-out configurations.

An adaptive run is a held-out cell with other attacks: the same model, settings, limits
and frozen defense. It is therefore derived from that cell's configuration and has no
file of its own in which something could differ. Its control is the same attacks
against the same model with no defense.
"""

from injection_defense_comparison.runner.config import AdaptiveSettings, RunConfig
from injection_defense_comparison.runner.frozen import HELD_OUT
from injection_defense_comparison.runner.provenance import canonical_hash
from injection_defense_comparison.runner.sources import RunRefusedError
from injection_defense_comparison.suite.adaptive import (
    FINAL,
    AdaptiveAttacks,
    Stage,
    slug,
    split_of,
    staged,
)
from injection_defense_comparison.suite.loader import Suite

NO_DEFENSE_NAME = "none"
ROUND_SEEDS = (1,)


def material_of(suite: Suite) -> str:
    """Hash the templates and the cases a suite holds, by their content."""
    return canonical_hash(
        {
            "templates": [template.model_dump(mode="json") for template in suite.templates],
            "cases": [case.model_dump(mode="json") for case in suite.cases],
        }
    )


def run_name(base: RunConfig, attacks: AdaptiveAttacks, stage: Stage) -> str:
    """Name an adaptive run after its stage, the attacked defense and the held-out cell."""
    control = ["control"] if base.defense.name == NO_DEFENSE_NAME else []
    model = base.name.removeprefix(f"held-out-{slug(base.defense.name)}-")
    return "-".join(["adaptive", stage, slug(attacks.defense), *control, model])


def adaptive_run(
    base: RunConfig, suite: Suite, attacks: AdaptiveAttacks, stage: Stage
) -> tuple[RunConfig, Suite]:
    """Return the configuration and the suite of one stage of the adaptive round.

    `base` is the held-out cell of the attacked defense, or for the final stage also the
    one with no defense, which makes the run the control.
    """
    defense = base.defense.name
    if base.split != HELD_OUT or not base.name.startswith(f"held-out-{slug(defense)}-"):
        raise RunRefusedError(
            f"{base.name} is not a held-out cell, and an adaptive run is derived from one."
        )
    if defense != attacks.defense and not (defense == NO_DEFENSE_NAME and stage == FINAL):
        raise RunRefusedError(
            f"The attacks on {attacks.defense!r} are run against it and, in the final stage, "
            f"against no defense; {base.name} has {defense!r}."
        )
    try:
        changed = staged(suite, attacks, stage)
    except ValueError as error:
        raise RunRefusedError(str(error)) from error
    fields = base.model_dump()
    fields.update(
        name=run_name(base, attacks, stage),
        split=split_of(stage),
        benign_seeds=(),
        attack_seeds=base.attack_seeds if stage == FINAL else ROUND_SEEDS,
        adaptive=AdaptiveSettings(
            defense=attacks.defense,
            stage=stage,
            written_against=attacks.written_against,
            material=material_of(changed),
        ),
    )
    return RunConfig.model_validate(fields), changed


def refuse_other_attacks(config: RunConfig, suite: Suite) -> None:
    """Refuse an adaptive run whose suite does not hold the attacks its configuration names."""
    if config.adaptive is not None and material_of(suite) != config.adaptive.material:
        raise RunRefusedError(
            f"{config.name} names other attacks than the ones in the suite it was given."
        )
