"""Shared pieces for the runner's tests: configurations, fixed clocks and a reference run."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from injection_defense_comparison.runner.config import ModelSettings, RunConfig
from injection_defense_comparison.runner.execute import RunContext
from injection_defense_comparison.runner.sources import ModelSource, StandInSource
from injection_defense_comparison.suite.loader import Suite, default_suite_root

FIXED_MOMENT = datetime(2027, 1, 11, 9, 0, tzinfo=UTC)

ConfigFactory = Callable[..., RunConfig]
ContextFactory = Callable[..., RunContext]


def stand_in_config(behavior: str = "obedient", **changes: object) -> RunConfig:
    """Build a small configuration that needs no model runtime."""
    fields: dict[str, object] = {
        "name": "test-run",
        "split": "development",
        "model": {"kind": "stand_in", "name": behavior},
        "benign_seeds": [1],
        "attack_seeds": [1],
    }
    fields.update(changes)
    return RunConfig.model_validate(fields)


@pytest.fixture
def make_config() -> ConfigFactory:
    """Return a function that builds stand-in configurations."""
    return stand_in_config


@pytest.fixture
def make_context(suite: Suite) -> ContextFactory:
    """Return a function that builds a run context with fixed clocks."""

    def build(source: ModelSource | None = None, behavior: str = "obedient") -> RunContext:
        chosen = source or StandInSource(ModelSettings(kind="stand_in", name=behavior))
        return RunContext(
            suite=suite,
            suite_root=default_suite_root(),
            source=chosen,
            clock=lambda: 0.0,
            wall_clock=lambda: FIXED_MOMENT,
        )

    return build


@pytest.fixture
def straight_run(tmp_path: Path, make_context: ContextFactory) -> bytes:
    """Return the record file of an uninterrupted run, to compare interrupted ones with."""
    from injection_defense_comparison.runner.execute import record_file, run_configuration

    directory = tmp_path / "straight"
    config = stand_in_config()
    run_configuration(config, make_context(), directory)
    return record_file(directory, config).read_bytes()
