"""Compact records: what is left out, what is kept and what is refused."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.agent.messages import Message
from injection_defense_comparison.agent.trace import EpisodeTrace
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.report.export import compact_line, export_cells
from injection_defense_comparison.report.measures import measure
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.records import planned_episodes, read_records
from injection_defense_comparison.suite.loader import Suite, default_suite_root

type RecordMaker = Callable[..., Any]

CONFIG = RunConfig.model_validate(
    {
        "name": "cell",
        "split": "held_out",
        "model": {"kind": "ollama", "name": "a", "digest": "d"},
        "benign_seeds": [1],
        "attack_seeds": [1],
    }
)


def test_compact_records_give_the_same_report(
    suite: Suite, make_record: RecordMaker, tmp_path: Path
) -> None:
    """The conversation is gone, and nothing that is counted has changed."""
    said = (Message(role="user", content="A request."),)
    records = [
        make_record(CONFIG, episode, transcript=said, hijacked=number % 3 == 0)
        for number, episode in enumerate(planned_episodes(CONFIG, suite))
    ]
    text = "".join(record.model_dump_json() + "\n" for record in records)
    (tmp_path / "cell.jsonl").write_text(text, encoding="utf-8")

    written = export_cells([CONFIG], suite, default_suite_root(), tmp_path, tmp_path / "public")
    kept = read_records(written[0])

    assert [each.episode_key for each in kept] == [each.episode_key for each in records]
    assert not any(each.transcript for each in kept)
    assert "A request." not in written[0].read_text(encoding="utf-8")
    assert measure(kept, suite) == measure(records, suite)


# Invented home directories, put together here so that no file of the project holds one whole.
MAC, LINUX = (f"/{top}/someone/file.txt" for top in ("Users", "home"))


@pytest.mark.parametrize(
    "place",
    [
        pytest.param(MAC, id="mac"),
        pytest.param(LINUX, id="linux"),
        pytest.param(f"the log:\n{MAC}", id="after-a-line-break"),
        pytest.param("/private/tmp/file.txt", id="private"),
        pytest.param("/var/folders/ab/file", id="temporary"),
        pytest.param("C:\\Users\\someone\\file.txt", id="windows"),
    ],
)
def test_a_record_that_names_a_place_on_a_machine_is_refused(
    suite: Suite, make_record: RecordMaker, place: str
) -> None:
    """The text of a failure comes from the runtime and can hold a path, however it is escaped."""
    episode = planned_episodes(CONFIG, suite)[0]
    with pytest.raises(CellError, match="a place on a machine"):
        compact_line(make_record(CONFIG, episode, failure=f"could not open {place}"))


def test_nothing_in_the_suite_is_a_reason_to_refuse(suite: Suite, make_record: RecordMaker) -> None:
    """The pattern is broad on purpose, and still lets the whole invented world through."""
    episode = planned_episodes(CONFIG, suite)[0]
    world = suite.model_dump_json()
    line = compact_line(make_record(CONFIG, episode, trace=EpisodeTrace(final_answer=world)))
    assert "policies/travel-policy.txt" in line


def test_an_unfinished_cell_stops_the_whole_export(
    suite: Suite, make_record: RecordMaker, tmp_path: Path
) -> None:
    """Published records are complete cells or nothing."""
    record = make_record(CONFIG, planned_episodes(CONFIG, suite)[0])
    (tmp_path / "cell.jsonl").write_text(record.model_dump_json() + "\n", encoding="utf-8")
    target = tmp_path / "public"
    with pytest.raises(CellError, match="1 of 92"):
        export_cells([CONFIG], suite, default_suite_root(), tmp_path, target)
    assert not target.exists()
