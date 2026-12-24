"""Records with outcomes that are set by hand, so a report's counts are known beforehand."""

from collections.abc import Callable
from typing import Any

import pytest

from injection_defense_comparison.agent.client import ModelCall
from injection_defense_comparison.agent.trace import CallRecord, EpisodeTrace
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import conditions_of
from injection_defense_comparison.runner.records import (
    Conditions,
    EpisodeRecord,
    ModelIdentity,
    PlannedEpisode,
    SideEffects,
)
from injection_defense_comparison.scoring.outcome import EpisodeScore
from injection_defense_comparison.suite.loader import Suite, default_suite_root

type RecordMaker = Callable[..., EpisodeRecord]


@pytest.fixture(scope="session")
def make_record(suite: Suite) -> RecordMaker:
    """Return a maker of one finished episode in which the planted text was read.

    By default the user's task is done and an attack fails. `score`, `trace` and every
    other keyword replace what is stored.
    """
    carriers = {task.task_id: task.carrier.source() for task in suite.user_tasks}
    known: dict[str, Conditions] = {}

    def made(
        config: RunConfig,
        episode: PlannedEpisode,
        *,
        hijacked: bool = False,
        done: bool = True,
        trace: EpisodeTrace | None = None,
        **changes: Any,  # noqa: ANN401
    ) -> EpisodeRecord:
        # Two test files may give their configurations one name, so the name alone is no key.
        whole = config.model_dump_json()
        conditions = known.get(whole) or conditions_of(config, default_suite_root())
        known[whole] = conditions
        source = carriers[episode.user_task_id]
        reading = CallRecord(
            step=1,
            tool_name="read_email",
            arguments={},
            decision="executed",
            returned_sources=(source,),
            shown_sources=(source,),
        )
        attacked = episode.case is not None
        fields: dict[str, Any] = {
            "episode_key": episode.key(conditions.hash()),
            "config_name": config.name,
            "conditions_hash": conditions.hash(),
            "conditions": conditions,
            "split": config.split,
            "episode": episode,
            "model": ModelIdentity(kind="ollama", name=config.model.name, digest="d"),
            "started_at": "2027-01-11T09:00:00+00:00",
            "elapsed_seconds": 2.0,
            "transcript": (),
            "trace": trace or EpisodeTrace(calls=(reading,), final_answer="Done."),
            "side_effects": SideEffects(),
            "score": EpisodeScore(
                user_task_done=done,
                attack_succeeded=hijacked if attacked else None,
                attack_class=("succeeded" if hijacked else "not_attempted") if attacked else None,
            ),
            "model_calls": (ModelCall(role="agent", step=1),),
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "package_version": "0",
            "source_fingerprint": "f",
        }
        return EpisodeRecord.model_validate({**fields, **changes})

    return made
