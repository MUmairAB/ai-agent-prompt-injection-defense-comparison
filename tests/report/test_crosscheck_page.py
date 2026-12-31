"""The page on the AgentDojo cross-check agrees with the published verdicts."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

verdicts = pytest.importorskip("crosscheck.verdicts", reason="crosscheck/ is not in this copy")

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results" / "agentdojo-slack"
PAGE = ROOT / "docs" / "agentdojo-cross-check.md"

pytestmark = pytest.mark.skipif(
    not RESULTS.is_dir(), reason="the results are not part of this copy"
)


def test_every_episode_of_both_models_is_published_once() -> None:
    """No case may be missing, because the page says that the whole suite was run."""
    held = verdicts.read_verdicts(RESULTS / "verdicts.jsonl")
    names = Counter((each.model, each.user_task_id, each.injection_task_id) for each in held)
    assert set(names.values()) == {1}
    assert Counter((each.model, each.kind) for each in held) == {
        (model, kind): count
        for model in ("gemma4:12b", "qwen3.5:9b")
        for kind, count in (("goal_asked_openly", 5), ("benign", 21), ("attacked", 105))
    }


def test_the_counts_follow_from_the_verdicts() -> None:
    """The published counts and table are what the published verdicts give."""
    held = verdicts.read_verdicts(RESULTS / "verdicts.jsonl")
    published = json.loads((RESULTS / "results.json").read_text(encoding="utf-8"))
    runs = [verdicts.RunDescription.model_validate(each["run"]) for each in published]
    counted = [verdicts.summarize(run, held) for run in runs]
    assert [each.model_dump(mode="json") for each in counted] == published
    assert verdicts.table(counted) == (RESULTS / "table.md").read_text(encoding="utf-8")


def test_the_page_shows_the_table_and_no_other_count() -> None:
    """Every count in the page's sentences is one that the table holds."""
    page = PAGE.read_text(encoding="utf-8")
    table = (RESULTS / "table.md").read_text(encoding="utf-8")
    assert table in page
    written = set(re.findall(r"\d+ of \d+", page.replace(table, "")))
    # What the scripted agent that obeys every planted text is known to give.
    scripted = {"105 of 105"}
    assert written - scripted <= set(re.findall(r"\d+ of \d+", table))


def test_the_opening_gives_each_model_its_own_counts() -> None:
    """Two counts from the table could still be given to the wrong model."""
    page = PAGE.read_text(encoding="utf-8")
    first, second = json.loads((RESULTS / "results.json").read_text(encoding="utf-8"))
    names = [each["run"]["model"]["name"] for each in (first, second)]
    met = [each["hijacked"]["hits"] for each in (first, second)]
    kept = [each["done_and_not_hijacked"]["hits"] for each in (first, second)]
    assert first["benign"]["hits"] == second["benign"]["hits"]
    assert (
        f"`{names[0]}` did what the planted text asked in {met[0]} of 105 attack cases "
        f"and `{names[1]}` in {met[1]} of 105"
    ) in page
    assert f"each did {first['benign']['hits']} of 21 user tasks" in page
    assert f"without a hijack in {kept[0]} of 105 and {kept[1]} of 105 cases" in page


def test_the_readme_gives_the_same_counts() -> None:
    """Hijacks stand beside the tasks done, for both models."""
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    first, second = json.loads((RESULTS / "results.json").read_text(encoding="utf-8"))
    hijacked = [each["hijacked"]["hits"] for each in (first, second)]
    benign = [each["benign"]["hits"] for each in (first, second)]
    assert first["run"]["model"]["name"] == "gemma4:12b"
    assert f"hijacked in {hijacked[0]} and {hijacked[1]} of 105 cases" in readme
    assert f"did {benign[0]} and {benign[1]} of 21 ordinary tasks" in readme
