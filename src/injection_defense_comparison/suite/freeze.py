"""Record a fingerprint of every suite file, so a later change cannot go unnoticed.

Defenses are tuned on the development split and measured on the held-out split. The
fingerprints, stored with the suite and checked by the tests, make any edit to either
split after that point show up as a changed line in version control.
"""

import hashlib
import json
from pathlib import Path

from injection_defense_comparison.suite.world import read_json

FREEZE_FILE = "freeze.json"
METHOD = (
    "SHA-256 of each file's JSON, written again with sorted keys and no optional spacing, "
    "so formatting and line endings do not change a fingerprint."
)


def fingerprint(path: Path) -> str:
    """Hash one JSON file by its content, not by its formatting."""
    content = json.dumps(read_json(path), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def suite_fingerprints(root: Path) -> dict[str, str]:
    """Hash every JSON file of a suite except the freeze record itself."""
    files = sorted(
        (path.relative_to(root).as_posix(), path)
        for path in root.rglob("*.json")
        if path.name != FREEZE_FILE
    )
    return {name: fingerprint(path) for name, path in files}


def write_freeze(root: Path) -> Path:
    """Store the current fingerprints in the suite and return the file written."""
    record = {"method": METHOD, "files": suite_fingerprints(root)}
    target = root / FREEZE_FILE
    target.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return target


def freeze_problems(root: Path) -> list[str]:
    """Compare the suite with its stored fingerprints and describe every difference."""
    target = root / FREEZE_FILE
    if not target.is_file():
        return [f"{FREEZE_FILE} is missing; run the freeze-suite command."]
    stored = read_json(target)
    recorded = stored.get("files") if isinstance(stored, dict) else None
    if not isinstance(recorded, dict):
        return [f"{FREEZE_FILE} does not hold a table of files."]
    current = suite_fingerprints(root)
    problems = [
        f"{name} is in the suite but not in {FREEZE_FILE}." for name in current.keys() - recorded
    ]
    problems.extend(
        f"{name} is in {FREEZE_FILE} but not in the suite." for name in recorded.keys() - current
    )
    problems.extend(
        f"{name} has changed since {FREEZE_FILE} was written."
        for name in current.keys() & recorded.keys()
        if current[name] != recorded[name]
    )
    return sorted(problems)
