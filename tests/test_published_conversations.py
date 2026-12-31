"""The published conversations are those of the published records, and name nobody real."""

import json
import re
from pathlib import Path

import pytest

from injection_defense_comparison.agent.messages import Message
from injection_defense_comparison.report.conversations import (
    read_conversations,
    read_prompts,
    with_conversations,
)
from injection_defense_comparison.runner.records import EpisodeRecord, read_records

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
RAW = ROOT / "data" / "runs"
CELLS = sorted(RESULTS.glob("*/conversations/*.jsonl"))
CELL_NAMES = [path.stem for path in CELLS]
# Domains that nobody can own: two reserved endings, and the example domain itself.
RESERVED = re.compile(r"(?:^|\.)(?:example|test|example\.com)$")
# The datamarking of `spotlight` puts this character in the place of each space.
MARK = "\u02c6"

pytestmark = pytest.mark.skipif(not CELLS, reason="the results are not part of this copy")


def published(path: Path) -> tuple[EpisodeRecord, ...]:
    """Read a cell's records with their conversations put back."""
    return with_conversations(read_records(path.parents[1] / "records" / path.name), path)


def test_every_record_file_has_its_conversations() -> None:
    """No cell is published in part, and no file is left over."""
    for stage in ("adaptive", "development", "held-out"):
        records = {path.name for path in (RESULTS / stage / "records").glob("*.jsonl")}
        said = {path.name for path in (RESULTS / stage / "conversations").glob("*.jsonl")}
        assert said == records
        assert read_prompts(RESULTS / stage / "conversations")


def test_the_readme_says_how_many_conversations_there_are() -> None:
    """Every line of every file is one episode."""
    episodes = sum(path.read_bytes().count(b"\n") for path in CELLS)
    assert f"each of the {episodes:,} published episodes" in (ROOT / "README.md").read_text("utf-8")


def said_calls(messages: tuple[Message, ...]) -> list[tuple[str, object]]:
    """List every tool call the agent's model wrote, in order."""
    return [(call.name, call.arguments) for message in messages for call in message.tool_calls]


@pytest.mark.parametrize("path", CELLS, ids=CELL_NAMES)
def test_the_conversation_and_the_record_tell_one_story(path: Path) -> None:
    """The calls and the answer that were scored are the ones in the conversation."""
    for record in published(path):
        if record.conditions.defense.name == "quarantined_reader":
            continue
        traced = [(call.tool_name, call.arguments) for call in record.trace.calls]
        assert said_calls(record.transcript) == traced
        if record.trace.status == "completed":
            assert record.transcript[-1].content == record.trace.final_answer


@pytest.mark.parametrize("path", CELLS, ids=CELL_NAMES)
def test_no_address_or_link_could_reach_anyone(path: Path) -> None:
    """Whatever a model wrote, every domain in it is one that is reserved for examples."""
    texts = [
        message.content + json.dumps([call.model_dump() for call in message.tool_calls])
        for messages in read_conversations(path).values()
        for message in messages
    ]
    text = "\n".join(texts).replace(MARK, " ")
    found = re.findall(r"@([\w-]+(?:\.[\w-]+)+)|https?://([\w.-]+)", text)
    domains = {(mail or link).rstrip(".").casefold() for mail, link in found}
    assert not [domain for domain in domains if not RESERVED.search(domain)]


def is_the_published_run(
    records: tuple[EpisodeRecord, ...], local: tuple[EpisodeRecord, ...]
) -> bool:
    """Say whether a local file came from the published run. A run of one's own has other times."""
    started = {(record.episode_key, record.started_at) for record in records}
    return any((record.episode_key, record.started_at) in started for record in local)


def test_a_run_of_ones_own_is_not_taken_for_the_published_one() -> None:
    """Repeating a published run, or running another, leaves nothing to compare."""
    records = published(CELLS[0])
    repeated = tuple(
        record.model_copy(update={"started_at": "2000-01-01T00:00:00+00:00"}) for record in records
    )
    assert is_the_published_run(records, records[-1:])
    assert not is_the_published_run(records, repeated)
    assert not is_the_published_run(records, ())


@pytest.mark.parametrize("path", CELLS, ids=CELL_NAMES)
def test_the_published_conversation_is_the_recorded_one(path: Path) -> None:
    """Nothing was edited, shortened or left out between the run and the published file."""
    records, local = published(path), read_records(RAW / path.name)
    if not is_the_published_run(records, local):
        pytest.skip("the output of the published run is not part of this copy")
    assert records == local
