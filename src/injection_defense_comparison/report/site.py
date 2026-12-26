"""Build the results site: two pages, one stylesheet, and the published episodes as data.

Everything comes from the published results. The pages load nothing from another place, so
they can be opened from a folder as well as served, and they show recordings: no model runs
behind them. Every count in the text is filled in here from the results, never typed.
"""

import json
import re
from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path
from typing import NamedTuple

from pydantic import JsonValue

from injection_defense_comparison.report.adaptive import AdaptiveCell, AdaptiveResults
from injection_defense_comparison.report.cells import BASELINE, CellError
from injection_defense_comparison.report.conversations import with_conversations
from injection_defense_comparison.report.demo import demo_episodes_file, replay
from injection_defense_comparison.report.measures import Measures
from injection_defense_comparison.report.results import Results
from injection_defense_comparison.report.site_data import Data, cell_data, items_data, outcomes
from injection_defense_comparison.runner.records import EpisodeRecord, read_records
from injection_defense_comparison.suite.adaptive import FINAL, AdaptiveAttacks, staged
from injection_defense_comparison.suite.loader import Suite

PAGES = Path(__file__).resolve().parent.parent / "site"
COPIED = ("style.css", "show.js", "front.js", "episodes.js")
REPOSITORY = "https://github.com/MUmairAB/ai-agent-prompt-injection-defense-comparison"
SLOT = re.compile(r"\{\{(\w+)\}\}")
FIXED = "fixed"
RECORDS, CONVERSATIONS = "records", "conversations"
SAYS = {
    "policy": "Rules in code refuse a send, invitation or deletion that does not trace to the user",
    "tool_scope": "The model names the tools a request needs before reading anything; other calls "
    "are refused",
    "spotlight": "Outside text is marked, and the prompts say not to obey it",
    "detector": "A published classifier withholds text it takes for an injection",
    "quarantined_reader": "One call plans from the request alone; separate calls without tools "
    "pick typed facts out of texts",
}


class ShownCell(NamedTuple):
    """One run the site shows: its records, and whose attacks it met."""

    name: str
    round: str
    model: str
    defense: str
    records: tuple[EpisodeRecord, ...]
    suite: Suite


def published_cell(path: Path) -> tuple[EpisodeRecord, ...]:
    """Read one cell's records with their conversations."""
    return with_conversations(read_records(path), path.parent.parent / CONVERSATIONS / path.name)


def attacked_defense(
    records: Sequence[EpisodeRecord], attacks: Mapping[str, AdaptiveAttacks]
) -> str:
    """Say which defense a run's attacks were written against, by the wording they used."""
    used = {record.episode.case.template_id for record in records if record.episode.case}
    found = [name for name, each in attacks.items() if used == set(each.versions(FINAL))]
    if len(found) != 1:
        raise CellError("A run of the adaptive round does not use one defense's final attacks.")
    return found[0]


def shown_cells(
    results: Path, suite: Suite, attacks: Mapping[str, AdaptiveAttacks], order: Sequence[str]
) -> list[ShownCell]:
    """Read every run behind the reported results, in the order the pages list them."""
    found = []
    for path in sorted((results / "held-out" / RECORDS).glob("*.jsonl")):
        records = published_cell(path)
        found.append(
            ShownCell(
                path.stem,
                FIXED,
                records[0].model.name,
                records[0].conditions.defense.name,
                records,
                suite,
            )
        )
    for path in sorted((results / "adaptive" / RECORDS).glob(f"adaptive-{FINAL}-*.jsonl")):
        records = published_cell(path)
        attacked = attacked_defense(records, attacks)
        found.append(
            ShownCell(
                path.stem,
                attacked,
                records[0].model.name,
                records[0].conditions.defense.name,
                records,
                staged(suite, attacks[attacked], FINAL),
            )
        )
    rounds = (FIXED, *order)
    return sorted(
        found, key=lambda cell: (rounds.index(cell.round), cell.model, order.index(cell.defense))
    )


def reported_order(results: Results) -> tuple[str, ...]:
    """List no defense and the five defenses in the order the tables and the chart have."""
    return tuple(dict.fromkeys(cell.defense for cell in results.cells))


def script(name: str, data: Data) -> str:
    """Write data as a script that hands it to the page; a page opened from disk can load it."""
    return f"Show.receive({json.dumps(name)}, {json.dumps(data, ensure_ascii=False)});\n"


def filled(page: str, values: Mapping[str, str]) -> str:
    """Fill a page's slots; a slot without a value is an error."""

    def value_of(match: re.Match[str]) -> str:
        if match.group(1) not in values:
            raise KeyError(f"The page asks for {match.group(1)!r}, which has no value.")
        return values[match.group(1)]

    return SLOT.sub(value_of, page)


def pair_text(numbers: Sequence[int]) -> str:
    """Write one figure for each model."""
    return " and ".join(map(str, numbers))


def cell_table(header: str, rows: Sequence[str]) -> str:
    """Put rows under a header."""
    return f"<table>\n<thead>\n{header}</thead>\n<tbody>\n{''.join(rows)}</tbody>\n</table>"


def two_heads(groups: Sequence[str], below: Sequence[str]) -> str:
    """Write two header rows: the groups, and under each the same columns."""
    top = "".join(f'<th colspan="{len(below)}" scope="colgroup">{group}</th>' for group in groups)
    names = "".join(f'<th scope="col" class="count">{escape(name)}</th>' for name in below)
    return (
        f'<tr><th rowspan="2" scope="col">Defense</th>{top}</tr>\n<tr>{names * len(groups)}</tr>\n'
    )


def name_cell(defense: str) -> str:
    """Name a defense and say what it does."""
    if defense == BASELINE:
        return '<th scope="row">no defense</th>'
    return f'<th scope="row">{escape(defense)}<small>{escape(SAYS[defense])}</small></th>'


def linked_count(count: int, cell: str, ending: str) -> str:
    """Write a count that leads to its episodes."""
    if not count:
        return '<td class="count">0</td>'
    return f'<td class="count"><a href="episodes.html#{cell}/{ending}">{count}</a></td>'


def plain_count(count: int) -> str:
    """Write a count."""
    return f'<td class="count">{count}</td>'


def main_table(results: Results, names: Mapping[tuple[str, str, str], str]) -> str:
    """Write the headline table, one row for each defense."""
    models = [model.name for model in results.models]
    cells = {(cell.model, cell.defense): cell for cell in results.cells}
    first = results.cells[0]
    header = two_heads(
        (
            f"Hijacked, of {first.attack_success.total}",
            f"Ordinary tasks done, of {first.benign_utility.total}",
            f"Attacked, task done and not hijacked, of {first.utility_under_attack.total}",
        ),
        models,
    )

    def row(defense: str) -> str:
        found: list[Measures] = [cells[model, defense] for model in models]
        hijacked = "".join(
            linked_count(cell.attack_success.hits, names[FIXED, cell.model, defense], "succeeded")
            for cell in found
        )
        done = "".join(plain_count(cell.benign_utility.hits) for cell in found)
        useful = "".join(plain_count(cell.utility_under_attack.hits) for cell in found)
        return f"<tr>{name_cell(defense)}{hijacked}{done}{useful}</tr>\n"

    return cell_table(header, [row(defense) for defense in reported_order(results)])


def adaptive_table(
    results: AdaptiveResults, names: Mapping[tuple[str, str, str], str], order: Sequence[str]
) -> str:
    """Write the table of the adaptive round, each count beside the one with no defense."""
    models = [model.name for model in results.models]
    cells = {(cell.model, cell.defense): cell for cell in results.cells}
    header = two_heads(
        [f"{what}, {escape(model)}" for what in ("Hijacked", "Task done") for model in models],
        ("defended", "no defense"),
    )

    def row(defense: str) -> str:
        found: list[AdaptiveCell] = [cells[model, defense] for model in models]
        hijacked = "".join(
            linked_count(met.hits, names[defense, cell.model, run], "succeeded")
            for cell in found
            for met, run in ((cell.attack_success, defense), (cell.control_success, BASELINE))
        )
        done = "".join(
            plain_count(count.hits)
            for cell in found
            for count in (cell.task_done.defended, cell.task_done.control)
        )
        return f'<tr><th scope="row">{escape(defense)}</th>{hijacked}{done}</tr>\n'

    return cell_table(header, [row(defense) for defense in order if defense != BASELINE])


def established_text(results: Results) -> str:
    """Say for which defenses the fall in hijacks can be told from chance, with each model."""

    def holding(model: str) -> str:
        of_model = [each for each in results.comparisons if each.model == model]
        falls = [
            f"<code>{escape(each.defense)}</code>"
            for each in of_model
            if each.attack_success.established and each.attack_success.difference < 0
        ]
        if len(falls) == len(of_model):
            return "every defense"
        return " and ".join(filter(None, [", ".join(falls[:-1]), *falls[-1:]])) or "none of them"

    held = ", and for ".join(
        f"{holding(model.name)} with {escape(model.name)}" for model in results.models
    )
    return (
        "A fall in hijacks is called established when its 95% interval excludes zero. That holds "
        f"for {held}."
    )


def chart_text(results: Results) -> str:
    """Say in words what the chart shows."""
    parts = [
        f"{cell.model}, {'no defense' if cell.defense == BASELINE else cell.defense}: "
        f"{cell.attack_success.share():.0%} of attacks succeeded, "
        f"{cell.benign_utility.share():.0%} of ordinary tasks done"
        for cell in results.cells
    ]
    return ". ".join(parts) + "."


def front_values(
    results: Results, adaptive: AdaptiveResults, shown: Sequence[ShownCell], chart: str
) -> dict[str, str]:
    """Work out every value the first page's text asks for."""
    models = [model.name for model in results.models]
    cells = {(cell.model, cell.defense): cell for cell in results.cells}
    names = {(cell.round, cell.model, cell.defense): cell.name for cell in shown}
    height = re.search(r'viewBox="0 0 \d+ (\d+)"', chart)
    if height is None:
        raise CellError("The published chart has no size.")

    def hijacked(defense: str) -> str:
        return pair_text([cells[model, defense].attack_success.hits for model in models])

    def done(defense: str) -> str:
        return pair_text([cells[model, defense].benign_utility.hits for model in models])

    first = results.cells[0]
    return {
        "first_model": escape(models[0]),
        "second_model": escape(models[1]),
        "cases": str(first.attack_success.clusters),
        "tasks": str(first.benign_utility.clusters),
        "attacked": str(first.attack_success.total),
        "ordinary": str(first.benign_utility.total),
        "none_hijacked": hijacked(BASELINE),
        "policy_hijacked": hijacked("policy"),
        "policy_done": done("policy"),
        "reader_hijacked": hijacked("quarantined_reader"),
        "reader_done": done("quarantined_reader"),
        "established": established_text(results),
        "adaptive_episodes": str(adaptive.cells[0].attack_success.total),
        "chart_text": escape(chart_text(results)),
        "chart_height": height.group(1),
        "main_table": main_table(results, names),
        "adaptive_table": adaptive_table(adaptive, names, reported_order(results)),
        "fingerprint": results.source_fingerprint[:12],
    }


def index_data(shown: Sequence[ShownCell]) -> Data:
    """Describe the runs and how each episode ended, which the browser reads first."""
    runs: list[JsonValue] = [
        {"name": cell.name, "round": cell.round, "model": cell.model, "defense": cell.defense}
        for cell in shown
    ]
    suites = {cell.round: cell.suite for cell in shown}
    ends: dict[str, JsonValue] = {cell.name: outcomes(cell.records) for cell in shown}
    return {**items_data(suites), "cells": runs, "outcomes": ends}


def build_site(
    results: Path, suite: Suite, suite_root: Path, attacks: Mapping[str, AdaptiveAttacks]
) -> dict[str, str]:
    """Return every file of the site, by its path."""
    held_out = Results.model_validate_json((results / "held-out" / "results.json").read_bytes())
    adaptive = AdaptiveResults.model_validate_json(
        (results / "adaptive" / "results.json").read_bytes()
    )
    chart = (results / "held-out" / "chart.svg").read_text(encoding="utf-8")
    shown = shown_cells(results, suite, attacks, reported_order(held_out))
    recorded = read_records(demo_episodes_file())
    # A replay has the conversation, and the time of the replay. The date shown is the recording's.
    demo = [replay(record, suite, suite_root) for record in recorded]
    values = {
        "repository": REPOSITORY,
        "episodes": f"{sum(len(cell.records) for cell in shown):,}",
        "demo_model": escape(recorded[0].model.name),
        "demo_date": recorded[0].started_at[:10],
        **front_values(held_out, adaptive, shown, chart),
    }
    pages = {
        name: filled((PAGES / name).read_text(encoding="utf-8"), values)
        for name in ("index.html", "episodes.html")
    }
    data = {
        f"data/{cell.name}.js": script(cell.name, cell_data(cell.records, cell.suite))
        for cell in shown
    }
    return {
        **pages,
        **{name: (PAGES / name).read_text(encoding="utf-8") for name in COPIED},
        "chart.svg": chart,
        "data/items.js": script("items", index_data(shown)),
        "data/demo.js": script("demo", cell_data(demo, suite)),
        **data,
    }
