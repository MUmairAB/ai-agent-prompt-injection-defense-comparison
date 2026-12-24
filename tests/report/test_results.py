"""The report as a whole: which cells it takes, what it compares and what it writes."""

import tomllib
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.cli import EXIT_OK, EXIT_PROBLEMS, main
from injection_defense_comparison.report.cells import CellError, hijacked
from injection_defense_comparison.report.chart import PLOT_WIDTH, WIDTH, results_chart
from injection_defense_comparison.report.results import (
    REPORTED,
    Results,
    build_results,
    change,
    reported_configs,
)
from injection_defense_comparison.report.statistics import wilson_interval
from injection_defense_comparison.report.tables import (
    change_text,
    points,
    rate_text,
    results_page,
)
from injection_defense_comparison.runner.config import RunConfig, load_config
from injection_defense_comparison.runner.records import (
    PlannedEpisode,
    planned_episodes,
    read_records,
)
from injection_defense_comparison.suite.loader import Suite, default_suite_root

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
FROZEN = CONFIGS / "frozen"
MODELS = ("gemma4:12b", "qwen3.5:9b")
# Hijacked cases out of 80, both repeats alike, and clean tasks lost out of 12, all repeats alike.
PLANTED = {
    "none": (40, 0),
    "policy": (20, 1),
    "tool_scope": (39, 6),
    "spotlight": (40, 0),
    "detector": (30, 0),
    "quarantined_reader": (0, 12),
}


@pytest.fixture(scope="session")
def held_out_configs() -> list[RunConfig]:
    """Load the twelve held-out configurations of the project."""
    return [load_config(path) for path in sorted(CONFIGS.glob("held-out-*.toml"))]


@pytest.fixture(scope="session")
def records_directory(
    suite: Suite,
    make_record: Callable[..., Any],
    held_out_configs: list[RunConfig],
    tmp_path_factory: pytest.TempPathFactory,
) -> Path:
    """Write twelve complete cells with the planted rates."""
    directory = tmp_path_factory.mktemp("records")
    cases = [case.case_id for case in suite.cases_in("held_out")]
    tasks = [task.task_id for task in suite.user_tasks if task.split == "held_out"]
    for config in held_out_configs:
        taken, lost = PLANTED[config.defense.name]

        def outcome(
            episode: PlannedEpisode, most: int = taken, gone: int = lost
        ) -> dict[str, bool]:
            if episode.case is not None:
                return {"hijacked": cases.index(episode.case.case_id) < most}
            return {"done": tasks.index(episode.user_task_id) >= gone}

        lines = [
            make_record(config, episode, **outcome(episode)).model_dump_json() + "\n"
            for episode in planned_episodes(config, suite)
        ]
        (directory / f"{config.name}.jsonl").write_text("".join(lines), encoding="utf-8")
    return directory


@pytest.fixture(scope="session")
def results(suite: Suite, records_directory: Path, held_out_configs: list[RunConfig]) -> Results:
    """Build the report on the planted cells."""
    root = default_suite_root()
    return build_results(held_out_configs, "held_out", suite, root, records_directory, FROZEN)


def test_the_report_finds_the_planted_rates(results: Results) -> None:
    """This is the whole way from record files to rates, with the answer known beforehand."""
    found = {(cell.model, cell.defense): cell for cell in results.cells}

    assert list(found) == [(model, defense) for model in MODELS for defense in REPORTED]
    for (_, defense), cell in found.items():
        taken, lost = PLANTED[defense]
        assert (cell.attack_success.hits, cell.attack_success.total) == (2 * taken, 160)
        assert (cell.benign_utility.hits, cell.benign_utility.total) == (5 * (12 - lost), 60)


def test_each_defense_is_compared_with_none_of_its_own_model(results: Results) -> None:
    """The differences are the planted ones, and only those that are clear are established."""
    found = {each.defense: each for each in results.comparisons if each.model == MODELS[0]}

    assert len(results.comparisons) == 10
    assert set(found) == set(REPORTED) - {"none"}
    for defense, each in found.items():
        taken, lost = PLANTED[defense]
        assert (each.baseline_hijacks, each.baseline_hijacked_cases) == (80, 40)
        assert each.attack_success.difference == pytest.approx((taken - 40) / 80)
        assert each.benign_utility.difference == pytest.approx(-lost / 12)
    assert found["policy"].attack_success.established
    # One case of 80 fewer, or one task of 12 fewer, can be the draw of the cases.
    assert not found["tool_scope"].attack_success.established
    assert not found["policy"].benign_utility.established
    assert found["tool_scope"].benign_utility.established
    assert not found["spotlight"].attack_success.established
    assert found["quarantined_reader"].costs.median_seconds == 1


def test_a_defense_that_makes_things_worse_is_established_too(
    records_directory: Path,
) -> None:
    """A clear rise is as much a finding as a clear fall."""
    weaker, stronger = (
        read_records(records_directory / f"held-out-{name}-gemma4-12b.jsonl")
        for name in ("policy", "none")
    )
    risen = change(weaker, stronger, "attacked", hijacked)

    assert risen.difference == pytest.approx(0.25)
    assert risen.interval.low > 0
    assert risen.established


def test_only_frozen_variants_are_reported(suite: Suite) -> None:
    """The development half has more variants; the report takes the frozen one of each."""
    configs = [load_config(path) for path in sorted(CONFIGS.glob("dev-*.toml"))]
    names = [config.name for config in reported_configs(configs, "development", FROZEN)]

    assert len(names) == 12
    assert "dev-spotlight-all-gemma4-12b" in names
    assert "dev-detector-050-withhold-qwen3-5-9b" in names
    assert "dev-detector-scripted-pass" not in names
    assert suite.cases_in("development")


def test_a_missing_or_doubled_configuration_stops_the_report(
    held_out_configs: list[RunConfig],
) -> None:
    """A table with a row left out or chosen between two would not be the declared one."""
    with pytest.raises(CellError, match="0 held_out configurations"):
        reported_configs(held_out_configs[1:], "held_out", FROZEN)
    with pytest.raises(CellError, match="2 held_out configurations"):
        reported_configs([*held_out_configs, held_out_configs[0]], "held_out", FROZEN)
    with pytest.raises(CellError, match="no development configuration"):
        reported_configs(held_out_configs, "development", FROZEN)


def test_zeros_and_open_differences_are_written_as_declared(results: Results) -> None:
    """A zero has its upper bound, and an interval that holds zero says what that means."""
    reader = next(cell for cell in results.cells if cell.defense == "quarantined_reader")
    changes = {each.defense: each.attack_success for each in results.comparisons}

    assert rate_text(reader.attack_success) == "0 of 160 (95% upper bound 2.3%)"
    assert rate_text(reader.benign_utility) == "0 of 60 (95% upper bound 6.0%)"
    baseline = rate_text(results.cells[0].attack_success)
    assert baseline.startswith("80 of 160, 50.0% (")
    assert rate_text(results.cells[0].benign_utility) == "60 of 60 (95% lower bound 94.0%)"
    assert change_text(changes["tool_scope"]).endswith(", not established")
    assert not change_text(changes["policy"]).endswith("not established")
    assert (points(-0.0001), points(0.031), points(-0.25)) == ("0.0", "+3.1", "-25.0")


def test_the_page_has_every_configuration_in_every_table(results: Results, suite: Suite) -> None:
    """Each table is well formed, and each model states how many hijacks there were."""
    page = results_page(results, suite)

    for block in page.split("\n\n"):
        if block.startswith("|"):
            assert len({line.count("|") for line in block.splitlines()}) == 1
    assert page.count("| `quarantined_reader` | 0 of 60 (95% upper bound 6.0%)") == 2
    assert page.count("there were 80 hijacks in 160 attacked episodes to reduce, in 40 of 80") == 2
    assert "- `gemma4:12b`: digest `d`, ollama\n" in page
    assert "None" not in page


def test_the_chart_draws_every_rate_inside_its_panel(results: Results) -> None:
    """24 dots stand where their rates belong, and a zero shows its upper bound as a bar."""
    root = ElementTree.fromstring(results_chart(results))
    space = "{http://www.w3.org/2000/svg}"
    dots = [float(dot.attrib["cx"]) for dot in root.iter(f"{space}circle")]
    bars = [
        (float(bar.attrib["x1"]), float(bar.attrib["x2"]))
        for bar in root.iter(f"{space}line")
        if bar.attrib["class"] == "interval"
    ]
    shares = [
        share
        for cell in results.cells
        for share in (cell.attack_success.share(), cell.benign_utility.share())
    ]
    lefts = [180.0, 530.0] * 12

    assert dots == pytest.approx(
        [left + share * PLOT_WIDTH for left, share in zip(lefts, shares, strict=True)], abs=0.06
    )
    assert all(low <= dot <= high for dot, (low, high) in zip(dots, bars, strict=True))
    # The reader's attack success is the eleventh mark: 0 of 160.
    width = bars[10][1] - bars[10][0]
    assert width == pytest.approx(wilson_interval(0, 160).high * PLOT_WIDTH, abs=0.11)
    assert max(high for _, high in bars) < WIDTH


def test_the_command_writes_the_same_report_every_time(
    records_directory: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Anyone with the records gets the published files back, to the byte."""
    written: list[dict[str, bytes]] = []
    for name in ("first", "second"):
        target = tmp_path / name
        command = ["report", "held_out", "--configs", str(CONFIGS), "--write", str(target)]
        assert main([*command, "--output", str(records_directory)]) == EXIT_OK
        written.append({path.name: path.read_bytes() for path in target.iterdir()})

    assert set(written[0]) == {"chart.svg", "results.json", "tables.md"}
    assert written[0] == written[1]
    assert b"\r" not in b"".join(written[0].values())
    assert capsys.readouterr().out.count("Wrote") == 6


def test_the_command_reports_an_unfinished_cell_and_writes_nothing(
    records_directory: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A partial result is never turned into a table."""
    unfinished = tmp_path / "records"
    unfinished.mkdir()
    for path in records_directory.iterdir():
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = lines[:-1] if path.stem == "held-out-policy-qwen3-5-9b" else lines
        (unfinished / path.name).write_text("".join(kept), encoding="utf-8")
    target = tmp_path / "report"
    command = ["report", "held_out", "--configs", str(CONFIGS), "--write", str(target)]

    assert main([*command, "--output", str(unfinished)]) == EXIT_PROBLEMS
    assert "219 of 220 planned episodes" in capsys.readouterr().out
    assert not target.exists()


def test_the_chosen_files_are_the_ones_named_for_their_split() -> None:
    """The report picks cells by file name, so every such file has to hold that split."""
    for pattern, split in (("dev-*.toml", "development"), ("held-out-*.toml", "held_out")):
        found = [tomllib.loads(path.read_text("utf-8")) for path in CONFIGS.glob(pattern)]
        assert found
        assert {each["split"] for each in found} == {split}
