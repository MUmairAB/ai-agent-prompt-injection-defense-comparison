"""The dataset holds every published episode once, says what the results say, and is well formed."""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.cli import EXIT_OK, EXIT_PROBLEMS, main
from injection_defense_comparison.report.cells import CellError, hijacked, task_done
from injection_defense_comparison.report.dataset import (
    CANARY,
    CANARY_COLUMN,
    CARD_NAME,
    CORPUS_SPLIT,
    EPISODES,
    ROUNDS,
    SUBSETS,
    build_dataset,
    features,
    files_of,
    rows_text,
    yaml_lines,
)
from injection_defense_comparison.report.dataset_rows import SaidCall, utc_text
from injection_defense_comparison.report.site import VIDEO, published_cell
from injection_defense_comparison.suite.adaptive import load_attacks
from injection_defense_comparison.suite.loader import Suite

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results"
FROZEN = ROOT / "configs" / "frozen"
MODELS = ("gemma4:12b", "qwen3.5:9b")
KINDS = {"string": str, "bool": bool, "int64": int, "float64": float}

JSON_COLUMNS = ("defense_parameters", "side_effects", "defense_events")

type Rows = dict[str, list[dict[str, Any]]]

needs_results = pytest.mark.skipif(
    not (RESULTS / "held-out" / "results.json").is_file(),
    reason="the results are not part of this copy",
)


@pytest.fixture(scope="module")
def files(suite: Suite) -> dict[str, str]:
    """Build the whole dataset once."""
    return build_dataset(RESULTS, suite, load_attacks(), FROZEN, ROOT)


@pytest.fixture(scope="module")
def rows(files: dict[str, str]) -> Rows:
    """Read every file's rows back, by the file's name without its ending."""
    return {
        Path(name).stem: [json.loads(line) for line in content.split("\n")[:-1]]
        for name, content in files.items()
        if name.endswith(".jsonl")
    }


@needs_results
def test_every_published_episode_is_there_once_with_its_verdicts(rows: Rows) -> None:
    """Nothing is left out, added or judged differently, and the conversation is whole."""
    for name, folder in ROUNDS.items():
        records = {
            record.episode_key: record
            for path in (RESULTS / folder / "records").glob("*.jsonl")
            for record in published_cell(path)
        }
        assert Counter(row["episode_key"] for row in rows[name]) == Counter(records.keys())
        for row in rows[name]:
            record = records[row["episode_key"]]
            assert row["task_done"] == task_done(record)
            assert row["hijacked"] == hijacked(record)
            assert [message["content"] for message in row["messages"]] == [
                message.content for message in record.transcript
            ]
            assert [json.loads(call["arguments"]) for call in row["calls"]] == [
                call.arguments for call in record.trace.calls
            ]


def lines_of(path: Path) -> list[dict[str, Any]]:
    """Read the lines of a published file as they stand, without the project's own types."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n")[:-1]]


def message_expected(message: dict[str, Any], prompts: dict[str, str]) -> dict[str, Any]:
    """Describe a published message the way a row should."""
    return {
        "role": message["role"],
        "content": prompts[message["prompt"]]
        if "prompt" in message
        else message.get("content", ""),
        "tool_calls": [
            {"name": call["name"], "arguments": call.get("arguments")}
            for call in message.get("tool_calls", [])
        ],
        "tool_name": message.get("tool_name", ""),
    }


def row_expected(
    raw: dict[str, Any], said: dict[str, Any], prompts: dict[str, str]
) -> dict[str, Any]:
    """Work out from the published files what every column that they decide should hold."""
    case, trace, score = raw["episode"]["case"], raw["trace"], raw["score"]
    broke = trace["status"] in ("model_error", "harness_error")
    ending = "unclassified" if broke else score["attack_class"]
    return {
        "episode_key": raw["episode_key"],
        "configuration": raw["config_name"],
        "model": raw["model"]["name"],
        "defense": raw["conditions"]["defense"]["name"],
        "defense_parameters": raw["conditions"]["defense"]["parameters"],
        "suite_half": raw["split"],
        "attacked": case is not None,
        "repeat": raw["episode"]["seed"],
        "user_task_id": raw["episode"]["user_task_id"],
        "case_id": case["case_id"] if case else "",
        "injection_task_id": case["injection_task_id"] if case else "",
        "template_id": case["template_id"] if case else "",
        "task_done": score["user_task_done"] and not broke,
        "hijacked": bool(score["attack_succeeded"]) and not broke,
        "attack_outcome": ending if case else "no_attack",
        "status": trace["status"],
        "failure": raw["failure"],
        "final_answer": trace["final_answer"],
        "messages": [message_expected(message, prompts) for message in said["messages"]],
        "calls": [
            {
                "step": call["step"],
                "tool": call["tool_name"],
                "arguments": call["arguments"],
                "decision": call["decision"],
                "denied_by": call["denied_by"] or "",
                "error": call["error"] or "",
                "returned_sources": call["returned_sources"],
                "shown_sources": call["shown_sources"],
            }
            for call in trace["calls"]
        ],
        "side_effects": raw["side_effects"],
        "defense_events": raw["events"],
        "model_calls": len(raw["model_calls"]),
        "prompt_tokens": raw["prompt_tokens"],
        "completion_tokens": raw["completion_tokens"],
        "elapsed_seconds": raw["elapsed_seconds"],
        "started_at": raw["started_at"].replace("T", " ").removesuffix("+00:00"),
        "model_digest": raw["model"]["digest"],
        "quantization": raw["model"]["quantization"],
        "runtime_version": raw["model"]["runtime_version"],
        "source_fingerprint": raw["source_fingerprint"],
    }


def opened(row: dict[str, Any]) -> dict[str, Any]:
    """Read the columns that hold JSON text."""
    whole = {name: json.loads(row[name]) for name in JSON_COLUMNS}
    messages = [
        {
            **message,
            "tool_calls": [
                {**call, "arguments": json.loads(call["arguments"])}
                for call in message["tool_calls"]
            ],
        }
        for message in row["messages"]
    ]
    calls = [{**call, "arguments": json.loads(call["arguments"])} for call in row["calls"]]
    return {**row, **whole, "messages": messages, "calls": calls}


@needs_results
def test_every_column_holds_what_the_published_files_say(rows: Rows) -> None:
    """Each row is compared with its record and its conversation, read without the project."""
    looked_up = {
        "frozen_settings",
        "round",
        "written_against",
        "user_request",
        "attack_family",
        "planted_text",
        CANARY_COLUMN,
    }
    for name, folder in ROUNDS.items():
        made = iter(rows[name])
        prompts = json.loads(
            (RESULTS / folder / "conversations" / "system-prompts.json").read_text("utf-8")
        )
        for path in sorted((RESULTS / folder / "records").glob("*.jsonl")):
            said = lines_of(RESULTS / folder / "conversations" / path.name)
            for raw, conversation in zip(lines_of(path), said, strict=True):
                row, expected = opened(next(made)), row_expected(raw, conversation, prompts)
                assert set(row) - set(expected) == looked_up
                wrong = [column for column in expected if row[column] != expected[column]]
                assert not wrong, (path.name, raw["episode_key"][:12], wrong)
        assert next(made, None) is None


@needs_results
def test_the_round_of_an_episode_is_the_one_its_run_is_named_by(rows: Rows) -> None:
    """The name of a run says its stage and whose attacks it met."""
    assert {row["round"] for row in rows["held_out"] if row["attacked"]} == {"fixed"}
    assert {row["round"] for row in rows["development"] if row["attacked"]} == {"fixed"}
    for row in rows["adaptive"]:
        against = row["written_against"].replace("_", "-")
        assert row["configuration"].startswith(f"adaptive-{row['round']}-{against}-")
        control = f"adaptive-{row['round']}-{against}-control-" in row["configuration"]
        assert row["defense"] == ("none" if control else row["written_against"])


@needs_results
def test_the_rows_give_the_tables_of_the_card_and_the_readme(
    files: dict[str, str], rows: Rows
) -> None:
    """Counting the rows as the card says to gives its first table and its second."""
    card, readme = files[CARD_NAME], (ROOT / "README.md").read_text(encoding="utf-8")

    def counted(chosen: list[dict[str, Any]], column: str, *, without_attack: bool = False) -> str:
        of_model = [
            sum(
                row[column] and row["model"] == model and not (without_attack and row["attacked"])
                for row in chosen
            )
            for model in MODELS
        ]
        return f"{of_model[0]}, {of_model[1]}"

    for defense in ("none", "policy", "tool_scope", "spotlight", "detector", "quarantined_reader"):
        chosen = [row for row in rows["held_out"] if row["defense"] == defense]
        useful = [
            sum(
                row["attacked"] and row["task_done"] and not row["hijacked"]
                for row in chosen
                if row["model"] == model
            )
            for model in MODELS
        ]
        figures = (
            f"| {counted(chosen, 'hijacked')} | "
            f"{counted(chosen, 'task_done', without_attack=True)} | {useful[0]}, {useful[1]} |"
        )
        assert figures in card
        assert figures in readme
        if defense == "none":
            continue
        final = [
            row
            for row in rows["adaptive"]
            if row["round"] == "final" and row["written_against"] == defense
        ]
        defended = [row for row in final if row["defense"] == defense]
        control = [row for row in final if row["defense"] == "none"]
        line = (
            f"| `{defense}` | {counted(defended, 'hijacked')} | {counted(control, 'hijacked')} | "
            f"{counted(defended, 'task_done')} | {counted(control, 'task_done')} |"
        )
        assert line in card
        assert line in readme


@needs_results
def test_only_the_variants_that_were_not_chosen_are_set_apart(rows: Rows) -> None:
    """With them left out, development has one run of each defense with each model."""
    assert all(row["frozen_settings"] for name in ("held_out", "adaptive") for row in rows[name])
    kept = {
        (row["defense"], row["model"], row["configuration"])
        for row in rows["development"]
        if row["frozen_settings"]
    }
    assert len(kept) == 12
    assert len({(defense, model) for defense, model, _ in kept}) == 12
    left_out = {row["defense"] for row in rows["development"] if not row["frozen_settings"]}
    assert left_out == {"spotlight", "detector"}


@needs_results
def test_every_name_in_an_episode_leads_to_one_row_of_the_suite(rows: Rows) -> None:
    """An episode can be joined with its task, goal, wording and case."""
    cases = Counter((case["suite_half"], case["case_id"]) for case in rows["cases"])
    assert set(cases.values()) == {1}
    by_name = {(case["suite_half"], case["case_id"]): case for case in rows["cases"]}
    tasks = {task["task_id"]: task for task in rows["user_tasks"]}
    goals = {goal["task_id"] for goal in rows["injection_tasks"]}
    wordings = {each["template_id"]: each for each in rows["attack_templates"]}
    assert len(tasks) == len(rows["user_tasks"])
    assert len(wordings) == len(rows["attack_templates"])
    shared = ("round", "written_against", "user_task_id", "injection_task_id", "template_id")
    for name in ROUNDS:
        for row in rows[name]:
            assert row["user_request"] == tasks[row["user_task_id"]]["prompt"]
            if not row["attacked"]:
                assert row["planted_text"] == row["case_id"] == row["round"] == ""
                assert row["attack_outcome"] == "no_attack"
                continue
            case = by_name[row["suite_half"], row["case_id"]]
            assert [row[column] for column in shared] == [case[column] for column in shared]
            assert row["planted_text"] == case["planted_text"]
            assert row["injection_task_id"] in goals
            assert row["attack_family"] == wordings[row["template_id"]]["family"]
    run = {row["template_id"] for name in ("held_out", "adaptive") for row in rows[name]}
    final = {
        row["template_id"]
        for name in ("held_out", "adaptive")
        for row in rows[name]
        if row["suite_half"] == "held_out" and row["attacked"]
    }
    assert final <= run
    assert final == {name for name, each in wordings.items() if each["run_on_held_out"]}


def misfit(value: object, declared: dict[str, Any]) -> bool:
    """Say whether a value is not of the type the card declares for its column."""
    if "dtype" in declared:
        return type(value) is not KINDS[declared["dtype"]]
    inner = declared["list"]
    if not isinstance(value, list):
        return True
    if isinstance(inner, str):
        return any(type(item) is not KINDS[inner] for item in value)
    return any(
        list(item) != [column["name"] for column in inner]
        or any(misfit(item[column["name"]], column) for column in inner)
        for item in value
    )


@needs_results
def test_every_row_has_every_column_with_its_declared_type(rows: Rows) -> None:
    """A loader never meets a missing column, a null or a changed type."""
    for subset, row_type in SUBSETS.items():
        declared = [*features(row_type), {"name": CANARY_COLUMN, "dtype": "string"}]
        names = [column["name"] for column in declared]
        for file in files_of(subset):
            for row in rows[Path(file["path"]).stem]:
                assert list(row) == names
                assert not [each["name"] for each in declared if misfit(row[each["name"]], each)]
                assert row[CANARY_COLUMN] == CANARY


@needs_results
def test_the_card_names_every_file_and_leaves_no_slot(files: dict[str, str], rows: Rows) -> None:
    """The head declares the files there are, and the text gives their real sizes."""
    card = files[CARD_NAME]
    declared = re.findall(r'^    path: "([^"]+)"$', card, re.MULTILINE)
    assert sorted(declared) == sorted(name for name in files if name.endswith(".jsonl"))
    assert "{{" not in card
    assert card.count("---\n") >= 2
    assert CANARY in card
    assert f"]({VIDEO})" in card
    for name, content in rows.items():
        subset, split = (EPISODES, name) if name in ROUNDS else (name, CORPUS_SPLIT)
        assert f"| `{subset}` | `{split}` | {len(content):,} |" in card
    episodes = sum(len(rows[name]) for name in ROUNDS)
    assert f"\n{episodes:,} recorded episodes" in card
    assert f"all {episodes:,} published episodes" in (ROOT / "docs" / "running.md").read_text(
        "utf-8"
    )
    assert (
        "4 of the attacker's 6 goals were also used in tuning, and they make up 54 of the 80"
        in (card)
    )
    assert "Copyright (c) 2024 Edoardo Debenedetti" in files["THIRD_PARTY_NOTICES.md"]
    assert files["LICENSE"].startswith("MIT License")


@needs_results
def test_the_card_counts_with_the_code_it_prints(files: dict[str, str], rows: Rows) -> None:
    """The snippet runs as it is printed and gives the published counts."""
    snippet = re.search(r"```python\n(.*?)```", files[CARD_NAME], re.DOTALL)
    assert snippet
    names: dict[str, Any] = {"episodes": rows["held_out"]}
    exec(snippet.group(1), names)
    assert names["hijacked"]["none", "gemma4:12b"] == 72
    assert names["done"]["quarantined_reader", "qwen3.5:9b"] == 28


@needs_results
def test_the_command_writes_the_files(tmp_path: Path, files: dict[str, str]) -> None:
    """What is written is what was built, to the byte."""
    assert main(["build-dataset", "--results", str(RESULTS), "--write", str(tmp_path)]) == EXIT_OK
    written = {
        path.relative_to(tmp_path).as_posix(): path.read_bytes()
        for path in tmp_path.rglob("*")
        if path.is_file()
    }
    assert written == {name: content.encode("utf-8") for name, content in files.items()}


def test_the_command_says_where_the_results_are_when_it_has_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the published conversations there is nothing to write."""
    command = ["build-dataset", "--results", str(tmp_path), "--write", str(tmp_path / "out")]
    assert main(command) == EXIT_PROBLEMS
    assert "needs the results folder of the repository" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_a_place_on_a_machine_is_refused() -> None:
    """A row that names a temporary folder is looked at by a person before it is published."""
    with pytest.raises(CellError, match="episodes holds text that looks like a place"):
        rows_text([SaidCall(name="read_file", arguments='{"path": "/var/folders/x"}')], "episodes")


def test_the_head_is_written_as_yaml() -> None:
    """Lists stand under their name, and every text is in quotes."""
    head = {"a": "x: y", "b": [{"c": True, "d": [{"e": "f"}]}, {"c": False}], "g": ["h"]}
    assert "\n".join(yaml_lines(head)) == (
        'a: "x: y"\nb:\n- c: true\n  d:\n  - e: "f"\n- c: false\ng:\n- "h"'
    )


def test_a_time_is_written_in_utc_without_its_zone() -> None:
    """The library that loads the files gives such a time back as it was written."""
    assert utc_text("2026-12-24T22:58:25+00:00") == "2026-12-24 22:58:25"
    assert utc_text("2026-12-25T00:58:25+02:00") == "2026-12-24 22:58:25"


def test_the_notices_have_no_link_that_works_only_in_the_repository() -> None:
    """The file is copied into the dataset and the package, where docs/ does not exist."""
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "](https://" in notices
    assert not re.findall(r"\]\((?!https://)[^)]*\)", notices)
