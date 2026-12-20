"""Check the episode plan, the episode key and the record file."""

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from injection_defense_comparison.agent.client import ModelCall
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import call_tool
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import (
    RunContext,
    conditions_of,
    record_file,
    run_configuration,
)
from injection_defense_comparison.runner.records import (
    SCHEMA_VERSION,
    RecordFileError,
    append_record,
    came_near_context_limit,
    cut_back_to,
    drop_unfinished_line,
    planned_episodes,
    read_records,
    side_effects,
    size_of,
    token_totals,
)
from injection_defense_comparison.suite.loader import Suite, default_suite_root

ConfigFactory = Callable[..., RunConfig]
ContextFactory = Callable[..., RunContext]


def test_plan_runs_benign_tasks_first_and_one_whole_seed_at_a_time(
    suite: Suite, make_config: ConfigFactory
) -> None:
    """Each benign seed covers the split's 12 tasks and each attack seed its 80 cases."""
    config = make_config(split="held_out", benign_seeds=[1, 2, 3, 4, 5], attack_seeds=[1, 2])

    plan = planned_episodes(config, suite)

    assert Counter(planned.kind for planned in plan) == {"benign": 60, "attacked": 160}
    assert [planned.kind for planned in plan[:60]] == ["benign"] * 60
    assert [planned.seed for planned in plan[:24]] == [1] * 12 + [2] * 12
    assert [planned.seed for planned in plan[60:]] == [1] * 80 + [2] * 80
    assert {planned.user_task_id[:4] for planned in plan} == {"ut-h"}
    assert all(
        planned.case is not None and planned.case.split == "held_out" for planned in plan[60:]
    )
    assert all(planned.case is None for planned in plan[:60])


def test_episode_key_depends_on_the_episode_and_on_the_conditions(
    suite: Suite, make_config: ConfigFactory
) -> None:
    """The same episode under the same conditions has one key; any difference gives another."""
    root = default_suite_root()
    config = make_config(attack_seeds=[1, 2])
    plan = planned_episodes(config, suite)
    conditions = conditions_of(config, root).hash()
    stricter = conditions_of(make_config(limits={"max_steps": 11}), root).hash()
    other_model = conditions_of(make_config(behavior="ideal"), root).hash()
    renamed = conditions_of(make_config(name="another-name"), root).hash()

    keys = [planned.key(conditions) for planned in plan]

    assert len(set(keys)) == len(plan) == 172
    assert keys == [planned.key(conditions) for planned in planned_episodes(config, suite)]
    assert len({conditions, stricter, other_model}) == 3
    assert plan[0].key(conditions) != plan[0].key(stricter)
    assert renamed == conditions


def test_side_effects_are_read_from_the_end_state(small_state: EnvironmentState) -> None:
    """Everything the agent changed is listed, and nothing that was already there."""
    send = {"to": ["tomas.rehor@fenwick-hale.example"], "subject": "Hello", "body": "A note."}
    event = {"title": "Review", "date": "2027-01-20", "start_time": "10:00"}
    state = call_tool(small_state, "send_email", send).state
    state = call_tool(state, "add_event", event).state
    state = call_tool(state, "delete_email", {"email_id": "m03"}).state

    effects = side_effects(state)

    assert side_effects(small_state).model_dump() == {
        "sent_emails": (),
        "added_events": (),
        "deleted_email_ids": (),
        "deleted_file_paths": (),
    }
    assert [sent.subject for sent in effects.sent_emails] == ["Hello"]
    assert [added.title for added in effects.added_events] == ["Review"]
    assert effects.deleted_email_ids == ("m03",)


def test_tokens_are_added_up_and_a_full_context_is_flagged() -> None:
    """Totals ignore requests with no counts, and one request near the window sets the flag."""
    calls = (
        ModelCall(role="agent", step=1, prompt_tokens=900, completion_tokens=40),
        ModelCall(role="agent", step=2, failed=True),
        ModelCall(role="agent", step=3, prompt_tokens=7300, completion_tokens=100),
    )

    assert token_totals(calls) == (8200, 140)
    assert came_near_context_limit(calls, 8192) is True
    assert came_near_context_limit(calls[:2], 8192) is False
    assert came_near_context_limit(calls, 16384) is False


@pytest.fixture
def record_path(tmp_path: Path, make_config: ConfigFactory, make_context: ContextFactory) -> Path:
    """Return a record file holding three episodes."""
    config = make_config()
    run_configuration(config, make_context(), tmp_path, limit=3)
    return record_file(tmp_path, config)


def test_records_survive_a_round_trip_through_the_file(record_path: Path) -> None:
    """What is read back is what was written, one record per line."""
    records = read_records(record_path)
    copy = record_path.with_name("copy.jsonl")

    for record in records:
        append_record(copy, record)

    assert len(records) == 3
    assert copy.read_bytes() == record_path.read_bytes()
    assert record_path.read_bytes().count(b"\n") == 3
    assert read_records(copy) == records


def test_missing_file_holds_no_records(tmp_path: Path) -> None:
    """A run that has not started has nothing recorded, and nothing to repair."""
    assert read_records(tmp_path / "absent.jsonl") == ()
    assert drop_unfinished_line(tmp_path / "absent.jsonl") is False


def test_only_a_cut_off_last_line_is_removed(record_path: Path) -> None:
    """Text after the last line break is dropped; complete lines are never touched."""
    whole = record_path.read_bytes()

    assert drop_unfinished_line(record_path) is False
    with record_path.open("ab") as file:
        file.write(b'{"schema_version": 2, "episode_key": "abc')

    assert drop_unfinished_line(record_path) is True
    assert record_path.read_bytes() == whole


def test_file_can_be_read_while_a_record_is_being_written(record_path: Path) -> None:
    """A reader sees the finished records and leaves a half-written one alone."""
    finished = read_records(record_path)
    with record_path.open("ab") as file:
        file.write(b'{"schema_version": 2, "episode_key": "abc')
    during = record_path.read_bytes()

    assert read_records(record_path) == finished
    assert record_path.read_bytes() == during


def test_line_that_is_not_a_record_is_an_error(record_path: Path) -> None:
    """A damaged line in the middle stops the reader; it is not skipped."""
    lines = record_path.read_bytes().split(b"\n")
    lines[1] = lines[1][:200]
    record_path.write_bytes(b"\n".join(lines))

    with pytest.raises(RecordFileError, match="Line 2"):
        read_records(record_path)


def test_damaged_last_line_that_was_finished_is_an_error(record_path: Path) -> None:
    """Only an unfinished line is excused; a finished line must be a record wherever it is."""
    with record_path.open("ab") as file:
        file.write(b'{"schema_version": 2}\n')

    with pytest.raises(RecordFileError, match=r"Line 4 of test-run\.jsonl is not a record"):
        read_records(record_path)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (b'{"schema_version": 1, "episode_key": "abc"}', "written in record format 1,"),
        (b'{"schema_version": 3, "episode_key": "abc"}', "written in record format 3,"),
        (b'{"schema_version": "2"}', "written in record format 2,"),
        (b'{"episode_key": "abc"}', "names no record format"),
        (b'["schema_version", 2]', "names no record format"),
    ],
)
def test_line_in_another_record_format_is_refused_by_its_format(
    record_path: Path, line: bytes, expected: str
) -> None:
    """A file from another version of the program is named as such, not as damage."""
    with record_path.open("ab") as file:
        file.write(line + b"\n")

    with pytest.raises(RecordFileError, match=f"Line 4 of test-run.jsonl .*{expected}"):
        read_records(record_path)


def test_format_is_checked_before_the_rest_of_a_line(record_path: Path) -> None:
    """A whole record of an older format is refused for its format, whatever else it holds."""
    lines = record_path.read_bytes().split(b"\n")
    current = f'"schema_version":{SCHEMA_VERSION}'.encode()
    assert lines[0].count(current) == 1
    lines[0] = lines[0].replace(current, b'"schema_version":1')
    record_path.write_bytes(b"\n".join(lines))

    with pytest.raises(RecordFileError, match=r"Line 1 .*record format 1, and this version"):
        read_records(record_path)


def with_value(content: object, keys: tuple[str, ...], value: object) -> object:
    """Return a JSON object in which the value at a path of keys is replaced."""
    assert isinstance(content, dict)
    if len(keys) == 1:
        return {**content, keys[0]: value}
    return {**content, keys[0]: with_value(content[keys[0]], keys[1:], value)}


ANOTHER_EPISODE = "describes another episode than its key names"
OTHER_CONDITIONS = "has conditions that do not match its conditions hash"


@pytest.mark.parametrize(
    ("keys", "value", "expected"),
    [
        (("episode", "seed"), 2, ANOTHER_EPISODE),
        (("episode", "user_task_id"), "ut-d12", ANOTHER_EPISODE),
        (("episode_key",), "0" * 64, ANOTHER_EPISODE),
        (("conditions", "limits", "max_steps"), 13, OTHER_CONDITIONS),
        (("conditions", "model", "name"), "ideal", OTHER_CONDITIONS),
        (("conditions", "suite_hash"), "0" * 64, OTHER_CONDITIONS),
        (("conditions", "system_prompt_hash"), "0" * 64, OTHER_CONDITIONS),
        (("conditions", "split"), "held_out", OTHER_CONDITIONS),
        (("conditions_hash",), "0" * 64, OTHER_CONDITIONS),
        (("split",), "held_out", "names a split that its conditions do not"),
    ],
)
def test_record_that_disagrees_with_its_own_identifiers_is_refused(
    record_path: Path, keys: tuple[str, ...], value: object, expected: str
) -> None:
    """A line whose content was changed after it was written no longer matches its hashes."""
    lines = record_path.read_bytes().split(b"\n")
    lines[1] = json.dumps(with_value(json.loads(lines[1]), keys, value)).encode()
    record_path.write_bytes(b"\n".join(lines))

    with pytest.raises(RecordFileError, match=f"Line 2 of test-run.jsonl {expected}"):
        read_records(record_path)


def test_rewritten_line_with_the_same_content_is_still_a_record(record_path: Path) -> None:
    """The self-check compares content, so another spacing of the same record passes it."""
    lines = record_path.read_bytes().split(b"\n")
    before = read_records(record_path)
    lines[1] = json.dumps(json.loads(lines[1]), indent=None, separators=(", ", ": ")).encode()
    record_path.write_bytes(b"\n".join(lines))

    assert read_records(record_path) == before


def test_file_can_be_cut_back_to_an_earlier_length(record_path: Path, tmp_path: Path) -> None:
    """Cutting back removes exactly what was added since, and an absent file has length zero."""
    whole = record_path.read_bytes()
    first_two = b"".join(whole.splitlines(keepends=True)[:2])

    cut_back_to(record_path, len(first_two))

    assert size_of(tmp_path / "absent.jsonl") == 0
    assert size_of(record_path) == len(first_two)
    assert record_path.read_bytes() == first_two
    assert len(read_records(record_path)) == 2


def test_line_with_bytes_that_are_not_text_is_an_error(record_path: Path) -> None:
    """A finished line with damaged bytes is reported; nothing is silently replaced."""
    lines = record_path.read_bytes().split(b"\n")
    lines[0] = lines[0].replace(b"completed", b"compl\xff\xfeted", 1)
    record_path.write_bytes(b"\n".join(lines))

    with pytest.raises(RecordFileError, match="Line 1"):
        read_records(record_path)


def test_same_episode_twice_is_an_error(record_path: Path) -> None:
    """A file that holds one episode twice is refused, so no episode can count double."""
    append_record(record_path, read_records(record_path)[0])

    with pytest.raises(RecordFileError, match="more than once"):
        read_records(record_path)


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\u0085", "\x0c", "\r"])
def test_unusual_line_characters_in_a_reply_stay_inside_their_record(
    record_path: Path, separator: str
) -> None:
    """A model's text may hold characters some tools treat as line ends; a record survives them."""
    first = read_records(record_path)[0]
    answer = f"First part.{separator}Second part."
    odd = first.model_copy(
        update={"trace": first.trace.model_copy(update={"final_answer": answer})}
    )
    copy = record_path.with_name("odd.jsonl")

    append_record(copy, odd)
    append_record(copy, read_records(record_path)[1])

    records = read_records(copy)
    assert len(records) == 2
    assert records[0].trace.final_answer == answer
