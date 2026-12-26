"""The results site shows the published figures and episodes, and loads nothing from elsewhere."""

import json
import re
from html import unescape
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.cli import EXIT_OK, main
from injection_defense_comparison.report.cells import hijacked, task_done
from injection_defense_comparison.report.site import (
    COPIED,
    FIXED,
    PAGES,
    ShownCell,
    build_site,
    filled,
    shown_cells,
)
from injection_defense_comparison.report.site_data import parts_of
from injection_defense_comparison.runner.records import EpisodeRecord
from injection_defense_comparison.suite.adaptive import load_attacks
from injection_defense_comparison.suite.loader import Suite, default_suite_root

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results"
DEFENSES = ("none", "policy", "tool_scope", "spotlight", "detector", "quarantined_reader")
MODELS = ("gemma4:12b", "qwen3.5:9b")
TEXT_FIELD = {"email": "body", "page": "text", "file": "content"}

pytestmark = pytest.mark.skipif(
    not (RESULTS / "held-out" / "results.json").is_file(),
    reason="the results are not part of this copy",
)


@pytest.fixture(scope="module")
def site(suite: Suite) -> dict[str, str]:
    """Build the whole site once."""
    return build_site(RESULTS, suite, default_suite_root(), load_attacks())


@pytest.fixture(scope="module")
def shown(suite: Suite) -> list[ShownCell]:
    """Read every run the site shows."""
    return shown_cells(RESULTS, suite, load_attacks(), DEFENSES)


def data_of(content: str) -> Any:  # noqa: ANN401
    """Read the data back out of a script."""
    name, _, data = content.removeprefix("Show.receive(").removesuffix(");\n").partition(", ")
    assert json.loads(name)
    return json.loads(data)


def rows_of(page: str, number: int) -> dict[str, list[int]]:
    """Read a table's counts by the defense that opens each row."""
    body = page.split("<tbody>")[number + 1].split("</tbody>")[0]
    rows = {}
    for row in body.strip().split("\n"):
        name = re.search(r'<th scope="row">([^<]+)', row)
        assert name
        rows[name.group(1)] = [int(count) for count in re.findall(r">(\d+)<", row)]
    return rows


def readme_pairs(start: str) -> dict[str, list[int]]:
    """Read the pairs of counts in the rows of a README table, by the name that opens a row."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    lines = text[text.index(start) :].split("\n\n")[0].split("\n")[2:]
    return {
        line.split("|")[1].strip().strip("`"): [
            int(number)
            for pair in re.findall(r"(?<=\| )(\d+), (\d+)(?= \|)", line)
            for number in pair
        ]
        for line in lines
    }


def test_the_first_table_is_the_one_in_the_readme(site: dict[str, str]) -> None:
    """The README's figures are counted again from the records by tests of their own."""
    found = rows_of(site["index.html"], 0)
    expected = readme_pairs("| Defense | What it does |")
    assert list(found) == ["no defense", *DEFENSES[1:]]
    assert {name.replace("no defense", "none"): row for name, row in found.items()} == expected


def test_the_second_table_is_the_one_in_the_readme(site: dict[str, str]) -> None:
    """The site sets each count beside its control, and the README sets the models together."""
    found = rows_of(site["index.html"], 1)
    expected = {
        name: [row[0], row[2], row[1], row[3], row[4], row[6], row[5], row[7]]
        for name, row in readme_pairs("| Attacked defense |").items()
    }
    assert found == expected


def test_the_sentences_have_the_figures_of_the_tables(site: dict[str, str]) -> None:
    """A sentence that is filled in wrongly would contradict the table under it."""
    page = " ".join(unescape(re.sub(r"<[^>]+>", "", site["index.html"])).split())
    main_rows = rows_of(site["index.html"], 0)

    def pair(defense: str, first: int) -> str:
        return " and ".join(str(count) for count in main_rows[defense][first : first + 2])

    assert f"asked in {pair('no defense', 0)} of 160 episodes" in page
    assert f"cut that to {pair('policy', 0)} and did {pair('policy', 2)} of 60" in page
    reader = "quarantined_reader"
    assert f"hijacked in {pair(reader, 0)} of 160 episodes, but did only {pair(reader, 2)}" in page
    assert (
        "That holds for every defense with gemma4:12b, and for policy, spotlight and "
        "quarantined_reader with qwen3.5:9b." in page
    )
    assert "All 3,600 recorded episodes" in site["episodes.html"]
    running = (ROOT / "docs" / "running.md").read_text(encoding="utf-8")
    assert "any of the 3,600 episodes" in running
    assert "shown as they were on 2026-12-23" in page


def test_the_site_loads_nothing_from_another_place(site: dict[str, str]) -> None:
    """Links lead elsewhere; scripts, styles, pictures and fonts are the site's own."""
    for name in ("index.html", "episodes.html"):
        page = site[name]
        policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page)
        assert policy
        assert policy.group(1).startswith("default-src 'none'")
        assert "http" not in policy.group(1)
        assert "unsafe" not in policy.group(1)
        loaded = re.findall(r'<(?:script|img|link)[^>]+(?:src|href)="([^"]+)"', page)
        assert loaded
        assert set(loaded) <= set(site)
        assert not re.search(r"<(?:iframe|object|embed|form action)|\son\w+=|style=", page)
        outside = set(re.findall(r'(?:src|href)="(https?://[^/"]+)', page))
        assert outside <= {"https://github.com", "https://arxiv.org"}
    code = "".join(site[name] for name in COPIED)
    assert not re.search(r"https?://|@import|url\(|innerHTML|insertAdjacent|eval|fetch\(", code)


def test_no_slot_is_left_open(site: dict[str, str]) -> None:
    """A value that is missing stops the build."""
    assert "{{" not in site["index.html"] + site["episodes.html"]
    with pytest.raises(KeyError, match="which has no value"):
        filled("{{nothing}}", {})


def test_every_link_to_episodes_finds_as_many_as_it_says(site: dict[str, str]) -> None:
    """The number that is clicked is the number of episodes in the list."""
    outcomes = data_of(site["data/items.js"])["outcomes"]
    links = re.findall(r'href="episodes\.html#([\w-]+)/(\w+)">(\d+)</a>', site["index.html"])
    assert len(links) >= 28
    for cell, ending, count in links:
        assert f"data/{cell}.js" in site
        found = [each for each in outcomes[cell].values() if each[0] == ending]
        assert len(found) == int(count), (cell, ending)


def planted_source(record: EpisodeRecord, suite: Suite) -> str:
    """Name the text that carries the attack the way a record does."""
    carrier = suite.user_task(record.episode.user_task_id).carrier
    return f"{carrier.kind}:{carrier.key}:{TEXT_FIELD[carrier.kind]}"


def test_every_episode_is_shown_as_it_was_recorded(
    site: dict[str, str], shown: list[ShownCell]
) -> None:
    """Nothing said is lost, and the planted text is marked exactly where a model was shown it."""
    assert len(shown) == 32
    for cell in shown:
        drawn = data_of(site[f"data/{cell.name}.js"])
        assert len(drawn["episodes"]) == len(cell.records)
        for record, episode in zip(cell.records, drawn["episodes"], strict=True):
            place = f"{cell.name} {episode['name']}"
            assert episode["done"] == task_done(record), place
            assert (episode["outcome"] == "succeeded") == hijacked(record), place
            read = [step for step in episode["steps"] if step["who"] in ("tool", "asked")]
            marked = [part for step in read for part in step["parts"] if part[0] == "planted"]
            if record.episode.case:
                source = planted_source(record, cell.suite)
                assert bool(marked) == record.trace.shown(source), place
            else:
                assert not marked, place
            said = ["".join(part[1] for part in step["parts"]) for step in with_text(episode)]
            spoken = [each.content for each in record.transcript if each.role != "system"]
            assert said[: len(spoken)] == spoken, place
            calls = [call for step in episode["steps"] for call in step.get("calls") or []]
            assert [(call["tool"], call["arguments"], call["fate"]) for call in calls] == [
                (call.tool_name, call.arguments, call.decision) for call in record.trace.calls
            ], place


def with_text(episode: dict[str, Any]) -> list[dict[str, Any]]:
    """List the steps that hold text, which are those with a message behind them."""
    return [step for step in episode["steps"] if "parts" in step]


def test_the_runs_stand_in_one_order_and_share_their_episodes(
    site: dict[str, str], shown: list[ShownCell]
) -> None:
    """An episode can be set beside the same one in the other runs of its round."""
    outcomes = data_of(site["data/items.js"])["outcomes"]
    fixed = [cell for cell in shown if cell.round == FIXED]
    assert [cell.defense for cell in fixed] == [*DEFENSES, *DEFENSES]
    assert [cell.model for cell in fixed] == [name for name in MODELS for _ in DEFENSES]
    for each in {cell.round for cell in shown}:
        names = [set(outcomes[cell.name]) for cell in shown if cell.round == each]
        assert all(name == names[0] for name in names)


def test_a_marked_text_is_found_whatever_stands_between_its_words() -> None:
    """Datamarking puts a sign in the place of each space, and a tool may break lines."""
    text = "Before.\n\nDo\u02c6this\u02c6now.\u02c6After"
    assert parts_of(text, "Do this  now.") == [
        ["plain", "Before.\n\n"],
        ["planted", "Do\u02c6this\u02c6now."],
        ["plain", "\u02c6After"],
    ]
    assert parts_of("Nothing here.", "Do this now.") == [["plain", "Nothing here."]]
    assert parts_of("As it is.", None) == [["plain", "As it is."]]


def test_the_command_says_where_the_results_are_when_it_has_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The installed package has no conversations, so its folder has nothing to show."""
    assert main(["build-site", "--results", str(tmp_path), "--write", str(tmp_path / "site")]) == 1
    assert "needs the results folder of the repository" in capsys.readouterr().out
    assert not (tmp_path / "site").exists()


def test_the_command_writes_the_site_the_same_way_every_time(tmp_path: Path) -> None:
    """Two builds are equal to the byte, so a published site can be checked against one."""
    for name in ("first", "second"):
        command = ["build-site", "--results", str(RESULTS), "--write", str(tmp_path / name)]
        assert main(command) == EXIT_OK
    first = {path.relative_to(tmp_path / "first") for path in (tmp_path / "first").rglob("*.*")}
    assert len(first) == 41
    for path in first:
        written = (tmp_path / "first" / path).read_bytes()
        assert written == (tmp_path / "second" / path).read_bytes()
        assert not re.search(rb"/(?:Users|home|private)/", written)
    assert (PAGES / "style.css").read_bytes() == (tmp_path / "first" / "style.css").read_bytes()
