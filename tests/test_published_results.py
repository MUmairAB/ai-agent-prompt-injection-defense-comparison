"""The published tables and pages say what the published records hold."""

import json
import re
from pathlib import Path

import pytest

from injection_defense_comparison.cli import EXIT_OK, main
from injection_defense_comparison.report.cells import complete_records
from injection_defense_comparison.report.measures import measure
from injection_defense_comparison.runner.config import load_config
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


@pytest.mark.parametrize("split", ["development"])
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
