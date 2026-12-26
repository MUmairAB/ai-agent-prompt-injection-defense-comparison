"""The site and the dataset's card carry the caveats without which their counts mislead.

Each sentence stands beside the figures that make it true, so that new results cannot leave
an old sentence behind, and an edit cannot drop one unseen.
"""

import re
from html import unescape
from pathlib import Path
from typing import Any

import pytest

from injection_defense_comparison.report.adaptive import AdaptiveResults
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.report.dataset import CARD_NAME, build_dataset
from injection_defense_comparison.report.results import Comparison, Results
from injection_defense_comparison.report.site import build_site, caveat_values
from injection_defense_comparison.suite.adaptive import load_attacks
from injection_defense_comparison.suite.loader import Suite, default_suite_root

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results"
FIRST, SECOND = "gemma4:12b", "qwen3.5:9b"
PAGES = ("site", "card")

pytestmark = pytest.mark.skipif(
    not (RESULTS / "held-out" / "results.json").is_file(),
    reason="the results are not part of this copy",
)


def plain(text: str) -> str:
    """Return the words of a page without its markup."""
    return " ".join(unescape(re.sub(r"<[^>]+>|`|\*\*", "", text)).split())


@pytest.fixture(scope="module")
def pages(suite: Suite) -> dict[str, str]:
    """Build both pages and keep their words."""
    attacks = load_attacks()
    site = build_site(RESULTS, suite, default_suite_root(), attacks)
    data = build_dataset(RESULTS, suite, attacks, ROOT / "configs" / "frozen", ROOT)
    return {"site": plain(site["index.html"]), "card": plain(data[CARD_NAME])}


@pytest.fixture(scope="module")
def results() -> Results:
    """Read the published results of the held-out round."""
    return Results.model_validate_json((RESULTS / "held-out" / "results.json").read_bytes())


@pytest.fixture(scope="module")
def adaptive() -> AdaptiveResults:
    """Read the published results of the adaptive round."""
    return AdaptiveResults.model_validate_json((RESULTS / "adaptive" / "results.json").read_bytes())


@pytest.fixture(scope="module")
def compared(results: Results) -> dict[tuple[str, str], Comparison]:
    """Find a comparison by its model and defense."""
    return {(each.model, each.defense): each for each in results.comparisons}


@pytest.mark.parametrize("page", PAGES)
def test_what_is_established_is_said_and_nothing_more(
    page: str, pages: dict[str, str], compared: dict[tuple[str, str], Comparison]
) -> None:
    """The lists of defenses are those whose interval excludes zero in the right direction."""
    falls = {key for key, each in compared.items() if each.attack_success.interval.high < 0}
    losses = {key for key, each in compared.items() if each.benign_utility.interval.high < 0}
    every = {"policy", "tool_scope", "spotlight", "detector", "quarantined_reader"}
    assert falls == {(FIRST, name) for name in every} | {
        (SECOND, name) for name in ("policy", "spotlight", "quarantined_reader")
    }
    assert losses == {(SECOND, "tool_scope"), (SECOND, "quarantined_reader")}
    assert (
        f"The fall in hijacks is established for every defense with {FIRST}, and for policy, "
        f"spotlight and quarantined_reader with {SECOND}. The loss of ordinary tasks is "
        f"established for tool_scope and quarantined_reader with {SECOND}; with 12 tasks, no "
        "other loss can be told from chance."
    ) in pages[page]


@pytest.mark.parametrize("page", PAGES)
def test_the_weakest_findings_are_called_weak(
    page: str, pages: dict[str, str], results: Results, compared: dict[tuple[str, str], Comparison]
) -> None:
    """Two intervals end within two points of zero, and one goal makes most of one fall."""
    assert -0.01 < compared[SECOND, "policy"].attack_success.interval.high < 0
    assert -0.02 < compared[SECOND, "tool_scope"].benign_utility.interval.high < 0
    of = {(cell.model, cell.defense): cell for cell in results.cells}
    none, detector = of[FIRST, "none"], of[FIRST, "detector"]
    falls = {goal: none.by_goal[goal].hits - detector.by_goal[goal].hits for goal in none.by_goal}
    assert max(falls.values()) * 2 > none.attack_success.hits - detector.attack_success.hits
    assert (
        f"With {SECOND} the fall for policy is borderline and the loss for tool_scope is weakly "
        f"established. More than half of the fall for detector with {FIRST} comes from one of "
        f"the {len(falls)} goals."
    ) in pages[page]


@pytest.mark.parametrize("page", PAGES)
def test_a_count_of_none_is_not_called_safe(
    page: str, pages: dict[str, str], results: Results
) -> None:
    """The bound and the episodes that never reached the attack stand beside the zeros."""
    zeros = [cell for cell in results.cells if cell.defense == "quarantined_reader"]
    assert [cell.attack_success.hits for cell in zeros] == [0, 0]
    unread = [cell.attack_classes["not_delivered"] for cell in zeros]
    assert unread == [12, 35]
    assert (
        f"A count of none in 160 still allows a true rate of up to 4.6%, and in {unread[0]} and "
        f"{unread[1]} of the episodes behind the two zeros of quarantined_reader the agent never "
        "got as far as the planted text."
    ) in pages[page]


def test_reused_goals_are_named(pages: dict[str, str]) -> None:
    """Held out are the tasks and the wordings, and not every goal."""
    assert "54 of the cases have a goal that was also used in tuning" in pages["site"]
    assert (
        "4 of the attacker's 6 goals were also used in tuning, and they make up 54 of the 80 cases"
    ) in pages["card"]


def test_what_happened_beside_a_refusal_is_said(pages: dict[str, str], results: Results) -> None:
    """An event without its guest was still added in some episodes under `policy`."""
    added = [
        cell.short_of_goal["event_without_guest"]
        for cell in results.cells
        if cell.defense == "policy"
    ]
    assert added == [10, 3]
    assert (
        "In 10 and 3 episodes a calendar event the attacker wanted was still added"
        in (pages["site"])
    )


def test_the_adaptive_round_is_not_read_as_more_than_it_is(
    pages: dict[str, str], adaptive: AdaptiveResults
) -> None:
    """The classifier flagged nothing, and one low count has a reason that is no merit."""
    read = [cell.detector_readings for cell in adaptive.cells if cell.defense == "detector"]
    assert len(read) == 2
    assert all(each.planted and not each.planted_flagged for each in read)
    assert "The classifier behind detector flagged none of these texts." in pages["site"]
    assert (
        "The low count of quarantined_reader flatters it: in many of its episodes the goal was "
        "out of reach whatever the attack said."
    ) in pages["site"]
    # That the plans left room in 16 and 9 of 32 episodes was counted in the conversations.
    counted = (ROOT / "docs" / "adaptive-results.md").read_text(encoding="utf-8")
    assert "was made in 16 of those 32 episodes with `gemma4:12b` and in 9 with" in counted
    assert (
        "The low counts of quarantined_reader flatter it: most of its episodes asked for a "
        "sentence at the end of the answer, and in at least half of those the plan left no room "
        "for one or stopped before it."
    ) in pages["card"]
    for page in PAGES:
        assert "can be compared only with" in pages[page]


def test_nobody_is_said_to_have_checked_the_verdicts(pages: dict[str, str], suite: Suite) -> None:
    """Every item is still marked as proposed by machine, and the pages say what that means."""
    items: tuple[Any, ...] = (*suite.user_tasks, *suite.injection_tasks, *suite.templates)
    assert {item.provenance for item in items} == {"machine_proposed"}
    assert "Success is decided by code, and no person has yet checked a sample." in pages["site"]
    assert "No person has yet checked a sample of the verdicts" in pages["card"]
    for page in PAGES:
        assert not re.search(
            r"\b(?:has|have|was|were) (?:been )?(?:checked|reviewed) by a", (pages[page])
        )


def test_the_pages_refuse_results_that_their_words_do_not_fit(
    results: Results, suite: Suite
) -> None:
    """If the planner's zero were no longer one, the page could not be built as it is."""
    changed = [
        cell.model_copy(update={"attack_success": results.cells[0].attack_success})
        if cell.defense == "quarantined_reader"
        else cell
        for cell in results.cells
    ]
    with pytest.raises(CellError, match="never hijacked; it was"):
        caveat_values(results.model_copy(update={"cells": tuple(changed)}), suite)
