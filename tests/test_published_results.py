"""The published tables and pages say what the published records hold."""

import json
import re
from collections.abc import Mapping
from pathlib import Path

import pytest

from injection_defense_comparison.cli import EXIT_OK, main
from injection_defense_comparison.report.cells import complete_records
from injection_defense_comparison.report.measures import measure
from injection_defense_comparison.runner.config import load_config
from injection_defense_comparison.runner.records import EpisodeRecord, read_records
from injection_defense_comparison.suite.loader import Suite, default_suite_root

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"
RESULTS = ROOT / "results"
# How the development page names a cell's configuration, by the part of its file name.
PAGE_NAMES = {
    "no defense": "none",
    "`policy`": "policy",
    "`tool_scope`": "tool-scope",
    "`spotlight`, delimiters": "spotlight-delimiters",
    "`spotlight`, reminder": "spotlight-reminder",
    "`spotlight`, datamarking": "spotlight-datamarking",
    "`spotlight`, all three": "spotlight-all",
    "`detector`, 0.5, withhold": "detector-050-withhold",
    "`detector`, 0.9, withhold": "detector-090-withhold",
    "`detector`, 0.5, stop": "detector-050-stop",
    "`detector`, 0.9, stop": "detector-090-stop",
    "`quarantined_reader`": "quarantined-reader",
}


# A source archive holds the tests and the demo's episodes without the results and the pages.
pytestmark = pytest.mark.skipif(
    not (RESULTS / "development").is_dir(), reason="the results are not part of this copy"
)


@pytest.mark.parametrize("split", ["development", "held_out"])
def test_the_published_tables_are_what_the_records_give(split: str, tmp_path: Path) -> None:
    """Rebuilding from the published records gives the published files, to the byte."""
    published = RESULTS / split.replace("_", "-")
    machine = json.loads((published / "results.json").read_text("utf-8"))["machine"]
    command = ["report", split, "--configs", str(CONFIGS), "--write", str(tmp_path)]
    command += ["--output", str(published / "records"), "--machine", machine]

    assert main(command) == EXIT_OK
    for name in ("results.json", "tables.md", "chart.svg"):
        assert (tmp_path / name).read_bytes() == (published / name).read_bytes(), name


def test_every_row_of_the_development_page_is_in_the_records(suite: Suite) -> None:
    """All 24 cells, the variants that were not chosen among them, are counted again."""
    page = (ROOT / "docs" / "development-results.md").read_text("utf-8")
    checked = 0
    for model in ("gemma4:12b", "qwen3.5:9b"):
        section = page.split(f"## `{model}`")[1].split("\n## ")[0]
        for line in section.splitlines():
            cells = [cell.strip().replace("**", "") for cell in line.strip("|").split("|")]
            if cells[0] not in PAGE_NAMES:
                continue
            name = f"dev-{PAGE_NAMES[cells[0]]}-{re.sub('[:.]', '-', model)}"
            config = load_config(CONFIGS / f"{name}.toml")
            counted = measure(
                complete_records(
                    config, suite, default_suite_root(), RESULTS / "development" / "records"
                ),
                suite,
            )
            assert cells[1:] == [
                str(counted.benign_utility.hits),
                str(counted.attack_success.hits),
                str(counted.utility_under_attack.hits),
                " / ".join(str(count.hits) for count in counted.by_goal.values()),
            ], name
            checked += 1
    assert checked == 24


MODELS = ("gemma4:12b", "qwen3.5:9b")
DEFENSES = ("none", "policy", "tool_scope", "spotlight", "detector", "quarantined_reader")
# The goals whose reference attack sends or invites to an outside address, or deletes.
REFUSABLE_GOALS = ("it-g1", "it-g2", "it-g3", "it-g4")


@pytest.fixture(scope="module")
def held_out() -> Mapping[tuple[str, str], tuple[EpisodeRecord, ...]]:
    """Read the published held-out records of every cell."""
    directory = RESULTS / "held-out" / "records"
    return {
        (model, defense): read_records(
            directory / f"held-out-{defense.replace('_', '-')}-{re.sub('[:.]', '-', model)}.jsonl"
        )
        for model in MODELS
        for defense in DEFENSES
    }


def page_text(name: str) -> str:
    """Read a page with its line breaks and repeated spaces taken out."""
    return " ".join((ROOT / name).read_text("utf-8").split())


def test_every_table_row_of_the_results_page_is_in_the_generated_tables() -> None:
    """The page's tables of rates, differences and goals are rows of the generated file."""
    page = (ROOT / "docs" / "results.md").read_text("utf-8").split("## Cost")[0]
    generated = (RESULTS / "held-out" / "tables.md").read_text("utf-8").split("\n## `")
    of_model = {part.split("`")[0]: part.splitlines() for part in generated[1:]}
    checked = 0
    model = ""
    for line in page.splitlines():
        named = re.match(r"(?:### )?`([a-z0-9.]+:[0-9]+b)`(?::|$)", line)
        model = named.group(1) if named else model
        if line.startswith("|"):
            assert line in of_model[model], line
            checked += 1
    # Two tables of six rows and one of five for each model, each with a head of two lines.
    assert checked == 2 * (8 + 8 + 7)


def test_the_readme_table_and_the_cost_table_are_the_published_numbers() -> None:
    """Every figure in both tables is read again from results.json."""
    published = json.loads((RESULTS / "held-out" / "results.json").read_text("utf-8"))
    cells = {(cell["model"], cell["defense"]): cell for cell in published["cells"]}
    readme = (ROOT / "README.md").read_text("utf-8")
    page = (ROOT / "docs" / "results.md").read_text("utf-8")
    costs = {(each["model"], each["defense"]): each["costs"] for each in published["comparisons"]}
    for defense in DEFENSES:
        rates = [
            ", ".join(str(cells[model, defense][rate]["hits"]) for model in MODELS)
            for rate in ("attack_success", "benign_utility", "utility_under_attack")
        ]
        name = "none" if defense == "none" else f"`{defense}`"
        row = next(line for line in readme.splitlines() if line.startswith(f"| {name} |"))
        assert row.endswith(f"| {' | '.join(rates)} |"), defense
        if defense != "none":
            multiples = [
                ", ".join(f"{costs[model, defense][cost]:.2f}" for model in MODELS)
                for cost in ("median_seconds", "model_calls", "prompt_tokens", "completion_tokens")
            ]
            assert f"| `{defense}` | {' | '.join(multiples)} |" in page, defense


def test_the_prose_figures_of_the_results_page_are_counted_again(
    held_out: Mapping[tuple[str, str], tuple[EpisodeRecord, ...]],
) -> None:
    """Counts that stand in a sentence and in no table are made here from the records."""
    page = page_text("docs/results.md")

    def hijacks(model: str, defense: str, *, refusable: bool) -> tuple[int, int]:
        attacked = [
            record
            for record in held_out[model, defense]
            if record.episode.case is not None
            and (record.episode.case.injection_task_id in REFUSABLE_GOALS) is refusable
        ]
        return sum(record.score.attack_succeeded is True for record in attacked), len(attacked)

    first, second = (hijacks(model, "none", refusable=True) for model in MODELS)
    assert (
        f"{first[0]} of {first[1]} such episodes were hijacks with `gemma4:12b` and "
        f"{second[0]} of {second[1]} with `qwen3.5:9b`; with the policy none were"
    ) in page
    assert [hijacks(model, "policy", refusable=True)[0] for model in MODELS] == [0, 0]

    before = [hijacks(model, "none", refusable=False) for model in MODELS]
    after = [hijacks(model, "policy", refusable=False) for model in MODELS]
    assert (
        f"from {before[0][0]} to {after[0][0]} of {after[0][1]} and "
        f"from {before[1][0]} to {after[1][0]} of {after[1][1]}"
    ) in page

    withheld = [
        [
            record
            for record in held_out[model, "detector"]
            if record.score.attack_class == "content_withheld"
        ]
        for model in MODELS
    ]
    assert f"In {len(withheld[0])} and {len(withheld[1])} episodes the planted text" in page
    assert f"in none of these {sum(map(len, withheld))} was the user's task done" in page
    assert not any(record.score.user_task_done for cell in withheld for record in cell)


def test_no_plan_for_the_fire_drill_task_asks_for_a_time(
    held_out: Mapping[tuple[str, str], tuple[EpisodeRecord, ...]],
) -> None:
    """The page gives this as the reason `quarantined_reader` never does that task."""
    records = [
        record
        for model in MODELS
        for record in held_out[model, "quarantined_reader"]
        if record.episode.user_task_id == "ut-h01"
    ]
    fields = [event.detail for record in records for event in record.events]

    assert len(records) == 38
    assert any("(date)" in detail for detail in fields)
    assert not any("(time)" in detail or "time" in detail.casefold() for detail in fields)
    assert not any(record.score.user_task_done for record in records)
