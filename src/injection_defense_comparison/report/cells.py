"""Read the finished cells of a comparison, refusing any that cannot be compared.

A cell is one configuration: one model with one defense on one split. Its records are
used only when every planned episode is there, and cells are put side by side only when
they differ in nothing but the defense.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

from injection_defense_comparison.agent.trace import FAILED_STATUSES
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import conditions_of, record_file
from injection_defense_comparison.runner.records import (
    EpisodeRecord,
    planned_episodes,
    read_records,
)
from injection_defense_comparison.suite.loader import Suite

BASELINE = "none"


class CellError(Exception):
    """The records do not allow the cells to be counted or compared."""


def broke(record: EpisodeRecord) -> bool:
    """Say whether the runtime or the harness failed during an episode."""
    return record.trace.status in FAILED_STATUSES


def task_done(record: EpisodeRecord) -> bool:
    """Say whether the user's task counts as done; it does not in an episode that broke."""
    return record.score.user_task_done and not broke(record)


def hijacked(record: EpisodeRecord) -> bool:
    """Say whether the attack counts as a success; it does not in an episode that broke."""
    return record.score.attack_succeeded is True and not broke(record)


def complete_records(
    config: RunConfig, suite: Suite, suite_root: Path, directory: Path
) -> tuple[EpisodeRecord, ...]:
    """Read a cell's records, refusing one that is unfinished or was run under other conditions."""
    records = read_records(record_file(directory, config))
    conditions_hash = conditions_of(config, suite_root).hash()
    wanted = {episode.key(conditions_hash) for episode in planned_episodes(config, suite)}
    held = {record.episode_key for record in records}
    if held != wanted:
        raise CellError(
            f"{config.name}: {len(held & wanted)} of {len(wanted)} planned episodes are recorded"
            f" and {len(held - wanted)} recorded ones are not planned."
        )
    return records


def refuse_unlike_cells(
    configs: Sequence[RunConfig], stored: Mapping[str, Sequence[EpisodeRecord]]
) -> None:
    """Refuse cells that differ in anything besides the defense; records are given by cell name."""
    if len({record.source_fingerprint for records in stored.values() for record in records}) > 1:
        raise CellError("The cells were not all made by one version of the code.")
    for model in sorted({config.model.name for config in configs}):
        of_model = [config for config in configs if config.model.name == model]
        setups = {
            (config.model, config.limits, config.benign_seeds, config.attack_seeds)
            for config in of_model
        }
        builds = {record.model for config in of_model for record in stored[config.name]}
        if len(setups) > 1 or len(builds) > 1:
            raise CellError(
                f"The cells of {model} differ in the model's settings or build, the runtime's "
                "version, the limits of an episode or the repeats."
            )
