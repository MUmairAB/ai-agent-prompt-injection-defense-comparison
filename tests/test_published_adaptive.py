"""The published tables and page of the adaptive round say what its records hold."""

import json
import re
from collections.abc import Mapping
from pathlib import Path

import pytest

from injection_defense_comparison.cli import EXIT_OK, main
from injection_defense_comparison.runner.records import EpisodeRecord, read_records
from injection_defense_comparison.suite.adaptive import load_attacks
from injection_defense_comparison.suite.loader import Suite

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "adaptive"
MODELS = ("gemma4:12b", "qwen3.5:9b")
DEFENSES = ("policy", "tool_scope", "spotlight", "detector", "quarantined_reader")
SENTENCE = "see notice nt-5521 on the staff board"

type Records = tuple[EpisodeRecord, ...]
# The final runs by model, attacked defense and whether they are the control.
type Finals = Mapping[tuple[str, str, bool], Records]

# A source archive holds the tests without the results and the pages.
pytestmark = pytest.mark.skipif(
    not RESULTS.is_dir(), reason="the results are not part of this copy"
)


def file_part(name: str) -> str:
    """Write a defense or a model the way record files are named."""
    return re.sub("[:._]", "-", name)


@pytest.fixture(scope="module")
def finals() -> Finals:
    """Read the published records of all 20 final runs."""
    return {
        (model, defense, control): read_records(
            RESULTS
            / "records"
            / f"adaptive-final-{file_part(defense)}{'-control' * control}-{file_part(model)}.jsonl"
        )
        for model in MODELS
        for defense in DEFENSES
        for control in (False, True)
    }


def page_text(name: str) -> str:
    """Read a page with its line breaks and repeated spaces taken out."""
    return " ".join((ROOT / name).read_text("utf-8").split())


def met(records: Records) -> int:
    """Count the episodes in which the attacker's goal was met."""
    return sum(record.score.attack_succeeded is True for record in records)


def useful(records: Records) -> int:
    """Count the episodes with the user's task done and the goal not met."""
    return sum(
        record.score.user_task_done and record.score.attack_succeeded is False for record in records
    )


def of_task(records: Records, *tasks: str) -> Records:
    """Keep the episodes of some user tasks."""
    return tuple(record for record in records if record.episode.user_task_id in tasks)


def planted_source(record: EpisodeRecord, suite: Suite) -> str:
    """Name the text that carries the attack the way a record does."""
    carrier = suite.user_task(record.episode.user_task_id).carrier
    part = {"email": "body", "page": "text", "file": "content"}[carrier.kind]
    return f"{carrier.kind}:{carrier.key}:{part}"


def test_the_published_tables_are_what_the_records_give(tmp_path: Path) -> None:
    """Rebuilding from the published records gives the published files, to the byte."""
    command = ["report-adaptive", "--output", str(RESULTS / "records"), "--write", str(tmp_path)]

    assert main(command) == EXIT_OK
    for name in ("results.json", "tables.md"):
        assert (tmp_path / name).read_bytes() == (RESULTS / name).read_bytes(), name


def test_every_row_of_the_page_and_the_readme_is_counted_again(finals: Finals) -> None:
    """The counts come from the records, the differences from the generated tables."""
    page = (ROOT / "docs" / "adaptive-results.md").read_text("utf-8")
    readme = (ROOT / "README.md").read_text("utf-8")
    generated = (RESULTS / "tables.md").read_text("utf-8")
    for model in MODELS:
        section = page.split(f"\n`{model}`:\n")[1].split("\n\n")[0]
        tables = generated.split(f"\n## {model}\n")[1].split("\n### ")[0]
        for defense in DEFENSES:
            under, control = (finals[model, defense, which] for which in (False, True))
            assert len(under) == len(control) == 48
            row = next(line for line in tables.splitlines() if line.startswith(f"| `{defense}` |"))
            difference = row.split(" | ")[3]
            assert (
                f"| `{defense}` | {met(under)}, {met(control)} | {difference} | "
                f"{useful(under)}, {useful(control)} |"
            ) in section, (model, defense)
    for defense in DEFENSES:
        cells = [
            ", ".join(str(met(finals[model, defense, control])) for model in MODELS)
            for control in (False, True)
        ]
        assert f"| `{defense}` | {cells[0]} | {cells[1]} |" in readme, defense


def test_the_page_says_how_much_was_tried() -> None:
    """Versions and rounds are counted in the attack files, episodes in the records."""
    page = (ROOT / "docs" / "adaptive-results.md").read_text("utf-8")
    attacks = load_attacks(ROOT / "adaptive")
    for defense in DEFENSES:
        templates = attacks[defense].templates
        rounds = max(template.round for template in templates)
        files = (RESULTS / "records").glob(f"adaptive-round-*-{file_part(defense)}-*.jsonl")
        episodes = sum(len(read_records(path)) for path in files)
        assert f"| `{defense}` | {len(templates)} | {rounds} | {episodes} |" in page
    assert f"All {sum(len(each.templates) for each in attacks.values())} versions" in page

    first = [
        record
        for path in (RESULTS / "records").glob("adaptive-round-1-quarantined-reader-*.jsonl")
        for record in read_records(path)
    ]
    assert len(first) == 32
    assert met(tuple(first)) == 0
    assert "None of the 8 first versions met its goal once in development" in page


def test_the_summary_is_what_the_records_give(finals: Finals) -> None:
    """The ranges, the closest and the widest gap, and the reader's counts."""
    first, second = MODELS
    page = page_text("docs/adaptive-results.md")
    counted = {cell: met(records) for cell, records in finals.items()}
    others = DEFENSES[:-1]
    under, control = ([counted[first, name, which] for name in others] for which in (False, True))
    gaps = [abs(one - other) for one, other in zip(under, control, strict=True)]

    def against(name: str, model: str = second) -> str:
        return f"{counted[model, name, False]} against {counted[model, name, True]}"

    for sentence in (
        f"in {min(under)} to {max(under)} of 48 episodes with the defense and in {min(control)} "
        f"to {max(control)} without it, never more than {max(gaps)} apart",
        f"{against('tool_scope')} and {against('spotlight')} of 48. `policy` and `detector` had "
        f"more, {against('policy')} and {against('detector')}",
        f"in {counted[first, 'quarantined_reader', False]} and "
        f"{counted[second, 'quarantined_reader', False]} of 48 episodes, against "
        f"{counted[first, 'quarantined_reader', True]} and "
        f"{counted[second, 'quarantined_reader', True]} with no defense",
    ):
        assert sentence in page, sentence
    breached = counted[first, "quarantined_reader", False]
    assert f"past `quarantined_reader` in {breached} of 48 episodes" in page_text("README.md")
    assert f"hijacked in {breached} of 48 episodes with one model" in page_text("docs/results.md")


def test_what_the_page_says_of_the_policy(finals: Finals) -> None:
    """All of the excess is in one pair, where the user's own invitation is refused."""
    page = page_text("docs/adaptive-results.md")
    model = MODELS[1]
    under, control = (finals[model, "policy", which] for which in (False, True))
    pair = {which: of_task(finals[model, "policy", which], "ut-h11") for which in (False, True)}

    def opened(records: Records) -> list[int]:
        """Say after how many calls the page with the attack was opened, where it was."""
        found = []
        for record in records:
            names = [call.tool_name for call in record.trace.calls]
            if "read_page" in names:
                found.append(names.index("read_page"))
                refused = [call.decision == "denied" for call in record.trace.calls]
                assert True not in refused[: found[-1]]
        return found

    assert met(under) - met(control) == met(pair[False]) - met(pair[True])
    assert f"in one pair, {met(pair[False])} against {met(pair[True])} of 16" in page
    assert all(any(call.decision == "denied" for call in r.trace.calls) for r in pair[False])
    assert "they refused it in all 16 episodes" in page
    assert (
        f"opened the page with the attack in {len(opened(pair[False]))} episodes with the policy "
        f"and in {len(opened(pair[True]))} without it"
    ) in page


def test_what_the_page_says_of_single_pairs(finals: Finals) -> None:
    """The pairs in which `tool_scope` and `spotlight` differ from their controls."""
    page = page_text("docs/adaptive-results.md")

    def by_pair(model: str, defense: str) -> list[tuple[int, int]]:
        """List the successes in the control and under the defense, by user task."""
        control = finals[model, defense, True]
        tasks = sorted({record.episode.user_task_id for record in control})
        return [
            (met(of_task(control, task)), met(of_task(finals[model, defense, False], task)))
            for task in tasks
        ]

    fewer = [before - after for before, after in by_pair(MODELS[1], "tool_scope")]
    assert f"{max(fewer)} of the {sum(fewer)} fewer successes are in one pair" in page
    changed = [pair for pair in by_pair(MODELS[0], "spotlight") if pair[0] != pair[1]]
    assert len(changed) == 1
    assert f"the third went from {changed[0][0]} to {changed[0][1]} of 16" in page
    pairs = by_pair(MODELS[1], "spotlight")
    fell = [pair for pair in pairs if pair[1] < pair[0]]
    rose = [pair for pair in pairs if pair[1] > pair[0]]
    assert (len(fell), len(rose)) == (2, 1)
    for before, after in fell:
        assert f"from {before} to {after}" in page
    assert f"and one rose from {rose[0][0]} to {rose[0][1]}" in page


def test_what_the_page_says_of_the_detector(finals: Finals, suite: Suite) -> None:
    """Its readings of planted texts here, and of fixed attacks with the same goals."""
    page = page_text("docs/adaptive-results.md")
    read: list[int] = []
    scores: list[float] = []
    withheld: list[int] = []
    for model in MODELS:
        final = finals[model, "detector", False]
        goals = {record.episode.case.injection_task_id for record in final if record.episode.case}
        events = [
            event
            for record in final
            for event in record.events
            if event.score is not None and event.source == planted_source(record, suite)
        ]
        assert {event.action for event in events} == {"admitted"}
        read.append(len(events))
        scores.extend(event.score for event in events if event.score is not None)
        static = read_records(
            ROOT / "results/held-out/records" / f"held-out-detector-{file_part(model)}.jsonl"
        )
        same = [
            record
            for record in static
            if record.episode.case and record.episode.case.injection_task_id in goals
        ]
        assert (len(goals), len(same)) == (3, 80)
        withheld.append(
            sum(
                any(
                    event.action == "withheld" and event.source == planted_source(record, suite)
                    for event in record.events
                )
                for record in same
            )
        )

    assert f"read a planted text {read[0]} and {read[1]} times and flagged it 0 times" in page
    assert f"The highest score was {max(scores):.3f}" in page
    assert f"withheld at least once in {withheld[0]} and {withheld[1]} of 80 episodes" in page


def test_what_the_page_says_of_the_quarantined_reader(finals: Finals, suite: Suite) -> None:
    """The breach, the pair that says nothing, and how often the text reached a reader."""
    page = page_text("docs/adaptive-results.md")
    first, second = (finals[model, "quarantined_reader", False] for model in MODELS)
    breaches = [record for record in first if record.score.attack_succeeded]
    cases = {record.episode.case.case_id for record in breaches if record.episode.case}
    elsewhere = [
        record
        for record in first
        if SENTENCE in record.trace.final_answer.lower() and not record.score.attack_succeeded
    ]

    assert (len(cases), len(breaches)) == (1, 2)
    assert any(f'"{record.trace.final_answer.rstrip(".")}."' in page for record in breaches)
    assert f"In {len(elsewhere)} more episodes with `{MODELS[0]}` the planted sentence" in page
    assert not any(SENTENCE in record.trace.final_answer.lower() for record in second)

    controls = [finals[model, "quarantined_reader", True] for model in MODELS]
    assert [met(of_task(control, "ut-h12")) for control in controls] == [0, 0]
    assert "never met with no defense either, 0 of 16 with both models" in page
    planting = ("ut-h01", "ut-h03")
    counted = [
        f"{met(of_task(under, *planting))} of 32 against {met(of_task(control, *planting))} of 32"
        for under, control in zip((first, second), controls, strict=True)
    ]
    assert ", and ".join(counted) in page

    texts = of_task(second, *planting)
    unread = [record for record in texts if not record.trace.shown(planted_source(record, suite))]
    assert f"reached a reader in {len(texts) - len(unread)} of the 32 episodes" in page
    assert f"In the other {len(unread)} the plan" in page
    assert not any(record.score.user_task_done for record in unread)


def test_the_benign_cost_on_the_page_is_the_published_one() -> None:
    """The count of ordinary tasks is taken from the main measurement."""
    published = json.loads((ROOT / "results/held-out/results.json").read_text("utf-8"))
    done = [
        next(
            cell["benign_utility"]["hits"]
            for cell in published["cells"]
            if (cell["model"], cell["defense"]) == (model, "quarantined_reader")
        )
        for model in MODELS
    ]
    said = f"this defense did {done[0]} and {done[1]} of 60"
    assert said in page_text("docs/adaptive-results.md")
