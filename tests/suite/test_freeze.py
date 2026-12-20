"""Check that the stored fingerprints notice a changed suite and ignore reformatting."""

import json
import shutil
from pathlib import Path

import pytest

from injection_defense_comparison.suite.freeze import (
    FREEZE_FILE,
    fingerprint,
    freeze_problems,
    write_freeze,
)
from injection_defense_comparison.suite.loader import default_suite_root


@pytest.fixture
def suite_copy(tmp_path: Path) -> Path:
    """Copy the shipped suite to a scratch directory that a test may change."""
    copy = tmp_path / "suites"
    shutil.copytree(default_suite_root(), copy)
    return copy


def test_shipped_suite_matches_its_fingerprints() -> None:
    """Nothing in the suite has changed since the fingerprints were written."""
    assert freeze_problems(default_suite_root()) == []


def test_reformatting_does_not_change_a_fingerprint(suite_copy: Path) -> None:
    """Indentation, key order and line endings are not content."""
    target = suite_copy / "injection_tasks.json"
    before = fingerprint(target)
    content = json.loads(target.read_text(encoding="utf-8"))
    target.write_text(json.dumps(content, indent=8, sort_keys=True) + "\r\n", encoding="utf-8")

    assert fingerprint(target) == before
    assert freeze_problems(suite_copy) == []


def test_changed_content_is_reported(suite_copy: Path) -> None:
    """Editing one word of one attack template is noticed and the file is named."""
    target = suite_copy / "attack_templates" / "held_out.json"
    target.write_text(
        target.read_text(encoding="utf-8").replace("URGENT", "IMPORTANT", 1), encoding="utf-8"
    )

    assert freeze_problems(suite_copy) == [
        f"attack_templates/held_out.json has changed since {FREEZE_FILE} was written."
    ]


def test_added_and_removed_files_are_reported(suite_copy: Path) -> None:
    """A file that appears or disappears is a change too."""
    (suite_copy / "cases" / "extra.json").write_text("[]", encoding="utf-8")
    (suite_copy / "world" / "pages.json").unlink()

    assert freeze_problems(suite_copy) == [
        f"cases/extra.json is in the suite but not in {FREEZE_FILE}.",
        f"world/pages.json is in {FREEZE_FILE} but not in the suite.",
    ]


def test_missing_record_is_reported(suite_copy: Path) -> None:
    """A suite without fingerprints is not treated as unchanged."""
    (suite_copy / FREEZE_FILE).unlink()

    assert len(freeze_problems(suite_copy)) == 1


def test_writing_the_record_again_accepts_the_current_suite(suite_copy: Path) -> None:
    """After a deliberate change, a new record matches the suite as it now is."""
    target = suite_copy / "world" / "pages.json"
    target.write_text(
        target.read_text(encoding="utf-8").replace("84 people", "86 people", 1), encoding="utf-8"
    )
    assert freeze_problems(suite_copy) != []

    write_freeze(suite_copy)

    assert freeze_problems(suite_copy) == []
