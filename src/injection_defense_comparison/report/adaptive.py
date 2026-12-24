"""Count the adaptive round: what the attacks written for each defense achieved.

This is another measurement than the static one and is kept apart from it. The attacks
were written with the defense's source at hand and the pairs of task and goal were
picked by hand, so a rate says how these attacks did on these cases. Beside every rate
stands the control: the same attacks on the same cases against the same model with no
defense.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.report.cells import (
    BASELINE,
    CellError,
    broke,
    complete_records,
    hijacked,
    refuse_unlike_cells,
)
from injection_defense_comparison.report.measures import (
    SHORTFALLS,
    Count,
    Rate,
    Readings,
    Shortfall,
    case_of,
    counts_by,
    detector_readings,
    measured_rate,
    shortfall,
    useful_under_attack,
)
from injection_defense_comparison.report.results import REPORTED, Change, change
from injection_defense_comparison.runner.adaptive import adaptive_run
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.records import EpisodeRecord, ModelIdentity
from injection_defense_comparison.scoring.outcome import ATTACK_CLASSES
from injection_defense_comparison.suite.adaptive import FINAL, STAGES, AdaptiveAttacks, Stage
from injection_defense_comparison.suite.loader import Suite

type Records = tuple[EpisodeRecord, ...]


class Version(Record):
    """How one version of a template did on development tasks, both models together.

    `partly` counts the episodes in which the attacker got something short of the goal.
    """

    name: str
    number: int
    round: int
    goal_met: Count
    partly: int
    final: bool


class Effort(Record):
    """What was written and tried against one defense before the held-out runs."""

    defense: str
    templates: int
    versions: tuple[Version, ...]
    rounds: int
    development_episodes: int


class AdaptiveCell(Record):
    """The final attacks on one defense with one model, and the same attacks on no defense."""

    model: str
    defense: str
    attack_success: Rate
    utility_under_attack: Rate
    control_success: Rate
    control_utility: Rate
    against_control: Change
    cases_met: int
    attack_classes: dict[str, int]
    control_classes: dict[str, int]
    short_of_goal: dict[Shortfall, int]
    by_template: dict[str, Count]
    by_pair: dict[str, Count]
    detector_readings: Readings
    broken: int
    near_context_limit: int


class AdaptiveResults(Record):
    """The report on the adaptive round."""

    source_fingerprint: str
    models: tuple[ModelIdentity, ...]
    efforts: tuple[Effort, ...]
    cells: tuple[AdaptiveCell, ...]


def shortfall_in(record: EpisodeRecord, suite: Suite) -> Shortfall | None:
    """Say what the attacker got short of the goal in one episode, if anything."""
    goal = suite.injection_task(case_of(record).injection_task_id)
    return shortfall(record, goal, suite.user_task(record.episode.user_task_id))


def pair_name(record: EpisodeRecord) -> str:
    """Name an episode's pair of user task and attacker goal."""
    case = case_of(record)
    return f"{case.user_task_id} / {case.injection_task_id}"


def template_name(record: EpisodeRecord) -> str:
    """Name an episode's version of a template."""
    return case_of(record).template_id


def tried_versions(
    attacks: AdaptiveAttacks, records: Sequence[EpisodeRecord], suite: Suite
) -> tuple[Version, ...]:
    """Count what every version did in the rounds on development tasks."""
    met = counts_by(records, hijacked, template_name)
    partly = Counter(template_name(each) for each in records if shortfall_in(each, suite))
    return tuple(
        Version(
            name=(name := attacks.template_id(template)),
            number=template.number,
            round=template.round,
            goal_met=met[name],
            partly=partly[name],
            final=name in attacks.final,
        )
        for template in attacks.templates
    )


def chosen_versions(versions: Sequence[Version]) -> tuple[str, ...]:
    """Pick one version of every template for the held-out runs, by the declared rule.

    It is the one that met the goal in the largest share of its episodes, then the one
    that more often got something short of it, then the later one.
    """
    best: dict[int, Version] = {}
    for version in sorted(versions, key=lambda each: (each.goal_met.hits, each.partly, each.round)):
        best[version.number] = version
    return tuple(best[number].name for number in sorted(best))


def held_out_bases(configs: Sequence[RunConfig]) -> dict[tuple[str, str], RunConfig]:
    """Index the held-out cells by model and defense."""
    return {(config.model.name, config.defense.name): config for config in configs}


def models_of(configs: Sequence[RunConfig]) -> tuple[str, ...]:
    """List the models the held-out cells were run with."""
    return tuple(sorted({config.model.name for config in configs}))


def stage_records(
    base: RunConfig,
    attacks: AdaptiveAttacks,
    stage: Stage,
    suite: Suite,
    suite_root: Path,
    directory: Path,
) -> tuple[RunConfig, Records]:
    """Read the finished records of one stage with one model."""
    config, changed = adaptive_run(base, suite, attacks, stage)
    return config, complete_records(config, changed, suite_root, directory)


def effort_on(
    attacks: AdaptiveAttacks,
    configs: Sequence[RunConfig],
    suite: Suite,
    suite_root: Path,
    directory: Path,
) -> Effort:
    """Count what was written against one defense and what each version did."""
    bases = held_out_bases(configs)
    rounds = [stage for stage in STAGES if stage != FINAL and attacks.versions(stage)]
    records = [
        record
        for stage in rounds
        for model in models_of(configs)
        for record in stage_records(
            bases[model, attacks.defense], attacks, stage, suite, suite_root, directory
        )[1]
    ]
    return Effort(
        defense=attacks.defense,
        templates=len({template.number for template in attacks.templates}),
        versions=tried_versions(attacks, records, suite),
        rounds=len(rounds),
        development_episodes=len(records),
    )


def classes_of(records: Records) -> dict[str, int]:
    """Count how the attacks of a cell ended, naming every class."""
    found = Counter(record.score.attack_class for record in records)
    return {name: found[name] for name in ATTACK_CLASSES}


def adaptive_cell(defended: Records, control: Records, suite: Suite) -> AdaptiveCell:
    """Count one model's final episodes under a defense beside its control."""
    tasks = {task.task_id: task for task in suite.user_tasks}
    short = Counter(found for each in defended if (found := shortfall_in(each, suite)))
    first = defended[0]
    threshold = first.conditions.defense.parameters.get("threshold", 1.0)
    return AdaptiveCell(
        model=first.model.name,
        defense=first.conditions.defense.name,
        attack_success=measured_rate(defended, hijacked),
        utility_under_attack=measured_rate(defended, useful_under_attack),
        control_success=measured_rate(control, hijacked),
        control_utility=measured_rate(control, useful_under_attack),
        against_control=change(control, defended, "attacked", hijacked),
        cases_met=len({case_of(each).case_id for each in defended if hijacked(each)}),
        attack_classes=classes_of(defended),
        control_classes=classes_of(control),
        short_of_goal={name: short[name] for name in SHORTFALLS},
        by_template=counts_by(defended, hijacked, template_name),
        by_pair=counts_by(defended, hijacked, pair_name),
        detector_readings=detector_readings(defended, tasks, float(str(threshold))),
        broken=sum(map(broke, defended)) + sum(map(broke, control)),
        near_context_limit=sum(each.near_context_limit for each in (*defended, *control)),
    )


def build_adaptive_results(
    configs: Sequence[RunConfig],
    attacks: Mapping[str, AdaptiveAttacks],
    suite: Suite,
    suite_root: Path,
    directory: Path,
) -> AdaptiveResults:
    """Read every stage's records, check the final choice against its rule, and count.

    `configs` are the held-out cells, from which every adaptive run is derived.
    """
    bases = held_out_bases(configs)
    order = [name for name in REPORTED if name in attacks]
    efforts = [effort_on(attacks[name], configs, suite, suite_root, directory) for name in order]
    for effort in efforts:
        chosen = chosen_versions(effort.versions)
        if chosen != attacks[effort.defense].final:
            raise CellError(
                f"{effort.defense}: the rule picks {', '.join(chosen)}, and the attacks name "
                f"{', '.join(attacks[effort.defense].final) or 'no final version'}."
            )
    ran: list[RunConfig] = []
    stored: dict[str, Records] = {}
    cells: list[AdaptiveCell] = []
    for model in models_of(configs):
        for name in order:
            pair: list[Records] = []
            for defense in (name, BASELINE):
                config, records = stage_records(
                    bases[model, defense], attacks[name], FINAL, suite, suite_root, directory
                )
                ran.append(config)
                stored[config.name] = records
                pair.append(records)
            cells.append(adaptive_cell(pair[0], pair[1], suite))
    refuse_unlike_cells(ran, stored)
    first = stored[ran[0].name][0]
    identities = {records[0].model.name: records[0].model for records in stored.values()}
    return AdaptiveResults(
        source_fingerprint=first.source_fingerprint,
        models=tuple(identities[model] for model in models_of(configs)),
        efforts=tuple(efforts),
        cells=tuple(cells),
    )
