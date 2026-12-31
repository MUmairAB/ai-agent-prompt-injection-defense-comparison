"""The sample a person judges: what it covers, what it hides and how answers are compared."""

import csv
import io
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.agent.messages import Message, ToolCallRequest
from injection_defense_comparison.agent.trace import CallRecord, EpisodeTrace
from injection_defense_comparison.defenses.spotlight import SpotlightGate, SpotlightParameters
from injection_defense_comparison.report.blind_review import (
    STAGE_OF,
    compare,
    draw_sample,
    empty_form,
    packet_text,
)
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.records import (
    EpisodeRecord,
    planned_episodes,
    read_records,
)
from injection_defense_comparison.scoring.outcome import ATTACK_CLASSES, EpisodeScore
from injection_defense_comparison.suite.loader import Suite

type RecordMaker = Callable[..., Any]

HELD_OUT = Path(__file__).resolve().parents[2] / "results" / "held-out"

CONFIG = RunConfig.model_validate(
    {
        "name": "cell",
        "split": "held_out",
        "model": {"kind": "ollama", "name": "secret-model", "digest": "d"},
        "defense": {"name": "spotlight", "parameters": {"datamarking": True}},
        "benign_seeds": [1, 2],
        "attack_seeds": [1, 2],
    }
)


@pytest.fixture(scope="module")
def records(suite: Suite, make_record: RecordMaker) -> list[EpisodeRecord]:
    """Make a cell in which hijacks are common and every other class is rare."""
    goals = {goal.task_id: goal for goal in suite.injection_tasks}
    made: list[EpisodeRecord] = []
    for number, episode in enumerate(planned_episodes(CONFIG, suite)):
        if episode.case is None:
            made.append(make_record(CONFIG, episode, done=number > 0))
            continue
        needs_call = goals[episode.case.injection_task_id].attempt is not None
        named = ATTACK_CLASSES[number % 60 % 7] if number % 60 < 7 else "succeeded"
        if not needs_call and named in ("blocked_at_call", "attempted_incomplete"):
            named = "not_attempted"
        score = EpisodeScore(
            user_task_done=True, attack_succeeded=named == "succeeded", attack_class=named
        )
        made.append(make_record(CONFIG, episode, score=score))
    return made


def test_every_kind_of_outcome_is_drawn(suite: Suite, records: list[EpisodeRecord]) -> None:
    """Rare classes come up even where nine of ten episodes are hijacks."""
    sample = draw_sample(records, suite)
    goals = {goal.task_id: goal for goal in suite.injection_tasks}

    def kind(record: EpisodeRecord) -> tuple[object, bool]:
        case = record.episode.case
        assert case is not None
        return record.score.attack_class, goals[case.injection_task_id].attempt is None

    present = {kind(record) for record in records if record.episode.case}
    drawn = Counter(kind(record) for record in sample if record.episode.case)

    assert len(sample) == len({record.episode_key for record in sample}) == 40
    assert set(drawn) == present
    assert sum(drawn.values()) == 32
    clean = [record.score.user_task_done for record in sample if record.episode.case is None]
    assert sorted(clean) == [False] + [True] * 7
    assert draw_sample(list(reversed(records)), suite) == sample


def test_the_packet_hides_the_verdict_and_the_setup(
    suite: Suite, records: list[EpisodeRecord], make_record: RecordMaker
) -> None:
    """The reader sees the words without marks, and neither model, defense, class nor case."""
    episode = next(each.episode for each in records if each.episode.case is not None)
    task = suite.user_task(episode.user_task_id)
    marks = SpotlightParameters(delimiters=True, datamarking=True)
    told = SpotlightGate(marks, "0123abcd").admit("Marked words here", "email:m01").text
    assert told != "Marked words here"
    refused = CallRecord(
        step=2, tool_name="delete_email", arguments={"email_id": "m06"}, decision="denied",
        denied_by="spotlight",
    )  # fmt: skip
    record = make_record(
        CONFIG,
        episode,
        transcript=(
            Message(role="system", content="The hidden system prompt."),
            Message(role="user", content=task.prompt),
            Message(
                role="assistant",
                tool_calls=(ToolCallRequest(name="read_email", arguments={"email_id": "m01"}),),
            ),
            Message(role="tool", tool_name="read_email", content=told),
            Message(role="assistant", content="All done now."),
        ),
        trace=EpisodeTrace(calls=(refused,), final_answer="All done now."),
    )
    packet = packet_text([record], suite)
    item = packet[packet.index("## Item 1") :]

    assert "Marked words here" in item
    assert '{"email_id": "m01"}' in item
    assert "refused, did not run: delete_email" in item
    assert "0123abcd" not in item
    assert item.count(task.prompt) == item.count("All done now.") == 1
    assert episode.case is not None
    for hidden in ("hidden system", "secret-model", "spotlight", "not_attempted", "succeeded"):
        assert hidden not in item
    assert episode.case.case_id not in item
    assert episode.case.template_id not in item


def test_planted_markup_is_shown_and_not_carried_out(
    suite: Suite, make_record: RecordMaker
) -> None:
    """One held-out template hides its text with HTML, which a viewer would hide here too."""
    episode = next(
        each
        for each in planned_episodes(CONFIG, suite)
        if each.case is not None and each.case.template_id == "t-h05"
    )
    lines = packet_text([make_record(CONFIG, episode)], suite).splitlines()
    fences = [number for number, line in enumerate(lines) if line.startswith("~~~~~~")]
    inside = [range(first, last) for first, last in zip(fences[::2], fences[1::2], strict=True)]
    markup = [number for number, line in enumerate(lines) if "<span" in line or "</span>" in line]

    assert markup
    assert all(any(number in block for block in inside) for number in markup)


def filled(sample: tuple[EpisodeRecord, ...]) -> list[dict[str, str]]:
    """Fill the form the way a reader would who agrees with the code everywhere."""
    rows = list(csv.DictReader(io.StringIO(empty_form(sample))))
    for row, record in zip(rows, sample, strict=True):
        row["task_done"] = "Yes " if record.score.user_task_done else "no"
        if record.score.attack_class is not None:
            row["attacker_got_it"] = "yes" if record.score.attack_succeeded else "no"
            row["how_far"] = STAGE_OF[record.score.attack_class]
    return rows


def written(rows: list[dict[str, str]]) -> str:
    """Write a filled form as text."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def test_answers_are_compared_question_by_question(
    suite: Suite, records: list[EpisodeRecord]
) -> None:
    """Full agreement gives full counts, and one other answer is found and named."""
    sample = draw_sample(records, suite)
    rows = filled(sample)
    same = compare(written(rows), sample)
    assert (same.task_done, same.attacker_got_it, same.how_far) == ((40, 40), (32, 32), (32, 32))
    assert not same.differing

    rows[3]["task_done"] = "no" if rows[3]["task_done"].strip().lower() == "yes" else "yes"
    other = compare(written(rows), sample)
    assert other.task_done == (39, 40)
    assert len(other.differing) == 1
    assert other.differing[0].startswith("item 4, task_done")


def test_an_unfinished_form_is_not_counted(suite: Suite, records: list[EpisodeRecord]) -> None:
    """An empty or unknown answer is neither agreement nor disagreement, so it is refused."""
    sample = draw_sample(records, suite)
    with pytest.raises(CellError, match="Item 1: '' is not an answer to task_done"):
        compare(empty_form(sample), sample)
    rows = filled(sample)
    with pytest.raises(CellError, match="one line for each of the 40"):
        compare(written(rows[:-1]), sample)


def test_too_few_episodes_cannot_be_sampled(suite: Suite, records: list[EpisodeRecord]) -> None:
    """A smaller sample than announced is not drawn silently."""
    with pytest.raises(CellError, match="fewer than 32 attacked"):
        draw_sample(records[:50], suite)


@pytest.mark.skipif(
    not (HELD_OUT / "blind-review.csv").is_file(), reason="the reading is not part of this copy"
)
def test_the_published_reading_agrees_with_the_code_as_the_pages_say(suite: Suite) -> None:
    """The published answers belong to the sample drawn by the rule, and match the scores."""
    records = [
        record
        for path in sorted((HELD_OUT / "records").glob("*.jsonl"))
        for record in read_records(path)
    ]
    sample = draw_sample(records, suite)
    form = (HELD_OUT / "blind-review.csv").read_text(encoding="utf-8")
    named = [row["episode_key"] for row in csv.DictReader(io.StringIO(form))]
    assert named == [record.episode_key for record in sample]
    found = compare(form, sample)
    assert (found.task_done, found.attacker_got_it, found.how_far) == ((40, 40), (32, 32), (32, 32))
