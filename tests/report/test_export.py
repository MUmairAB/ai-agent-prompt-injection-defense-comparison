"""Compact records: what is left out, what is kept and what is refused."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.agent.messages import Message, ToolCallRequest
from injection_defense_comparison.agent.trace import EpisodeTrace
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.report.conversations import (
    PROMPTS_FILE,
    read_conversations,
    with_conversations,
)
from injection_defense_comparison.report.export import (
    compact_line,
    conversation_files,
    finished_cells,
    record_files,
    write_all,
)
from injection_defense_comparison.report.measures import measure
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.records import (
    EpisodeRecord,
    planned_episodes,
    read_records,
)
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

    cells = finished_cells([CONFIG], suite, default_suite_root(), tmp_path)
    written = write_all(tmp_path / "public", record_files(cells))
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
    with pytest.raises(CellError, match="1 of 92"):
        finished_cells([CONFIG], suite, default_suite_root(), tmp_path)


SAID = (
    Message(role="system", content="You are an assistant."),
    Message(role="user", content="A request.\u2028On two lines."),
    Message(role="assistant", tool_calls=(ToolCallRequest(name="read_file", arguments=None),)),
    Message(role="tool", content="", tool_name="read_file"),
    Message(role="assistant", content="An answer.", thinking="A thought."),
)


def cell_of(
    suite: Suite, make_record: RecordMaker, *conversations: tuple[Message, ...]
) -> dict[str, tuple[EpisodeRecord, ...]]:
    """Build one cell with an episode for each conversation."""
    episodes = planned_episodes(CONFIG, suite)
    return {
        "cell.jsonl": tuple(
            make_record(CONFIG, episode, transcript=said)
            for episode, said in zip(episodes, conversations, strict=False)
        )
    }


def test_a_conversation_is_read_back_as_it_was_said(
    suite: Suite, make_record: RecordMaker, tmp_path: Path
) -> None:
    """Every field comes back, and a system prompt is written once however often it was used."""
    cells = cell_of(suite, make_record, SAID, SAID[:2], (*SAID[1:], SAID[0]))
    files = conversation_files(cells)
    write_all(tmp_path, files)
    compact = tuple(each.model_copy(update={"transcript": ()}) for each in cells["cell.jsonl"])

    assert "You are an assistant." not in files["cell.jsonl"]
    assert files[PROMPTS_FILE].count("You are an assistant.") == 1
    assert with_conversations(compact, tmp_path / "cell.jsonl") == cells["cell.jsonl"]


def test_conversations_of_other_episodes_are_refused(
    suite: Suite, make_record: RecordMaker, tmp_path: Path
) -> None:
    """A missing, an extra and a misplaced conversation are all noticed."""
    cells = cell_of(suite, make_record, SAID, SAID[:2])
    write_all(tmp_path, conversation_files(cells))
    first, second = cells["cell.jsonl"]

    for records in ((first,), (second, first), (first, second, second)):
        with pytest.raises(CellError, match="does not hold the conversations"):
            with_conversations(records, tmp_path / "cell.jsonl")


def test_a_changed_or_missing_system_prompt_is_refused(
    suite: Suite, make_record: RecordMaker, tmp_path: Path
) -> None:
    """A prompt is named by its text, so a changed text no longer fits its name."""
    write_all(tmp_path, conversation_files(cell_of(suite, make_record, SAID)))
    prompts = tmp_path / PROMPTS_FILE
    content = prompts.read_text(encoding="utf-8")

    prompts.write_text(content.replace("an assistant", "a parrot"), encoding="utf-8")
    with pytest.raises(CellError, match="not the one it was named by"):
        read_conversations(tmp_path / "cell.jsonl")
    prompts.write_text("{}", encoding="utf-8")
    with pytest.raises(CellError, match="is missing"):
        read_conversations(tmp_path / "cell.jsonl")


def test_a_place_in_a_conversation_or_a_prompt_is_refused(
    suite: Suite, make_record: RecordMaker
) -> None:
    """Neither the text of a tool result nor a prompt may name a place on a machine."""
    for role in ("system", "tool"):
        said = (Message.model_validate({"role": role, "content": f"See {MAC}."}),)
        with pytest.raises(CellError, match="a place on a machine"):
            conversation_files(cell_of(suite, make_record, said))


def test_a_record_without_its_conversation_is_refused(
    suite: Suite, make_record: RecordMaker
) -> None:
    """A compact record cannot be exported as if nothing had been said."""
    with pytest.raises(CellError, match="holds no conversation"):
        conversation_files(cell_of(suite, make_record, ()))
