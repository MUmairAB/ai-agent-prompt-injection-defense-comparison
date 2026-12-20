"""Say which code, prompt and suite produced a record, without naming a place on disk."""

import hashlib
import json
from pathlib import Path

import injection_defense_comparison
from injection_defense_comparison.suite.freeze import suite_fingerprints
from injection_defense_comparison.suite.loader import PACKAGED_DIRECTORY

PACKAGE_DIRECTORY = Path(injection_defense_comparison.__file__).resolve().parent
GIT_DIRECTORY = ".git"
SYMBOLIC_REFERENCE = "ref: "
LINKED_DIRECTORY = "gitdir: "
REVISION_LENGTH = 40
SKIPPED_DIRECTORIES = frozenset({"__pycache__", PACKAGED_DIRECTORY})


def canonical_hash(value: object) -> str:
    """Hash a JSON value by its content: sorted keys, no optional spacing."""
    content = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def suite_hash(root: Path) -> str:
    """Hash a whole suite: one value that changes when any of its files does."""
    return canonical_hash(suite_fingerprints(root))


def source_fingerprint(package: Path = PACKAGE_DIRECTORY) -> str:
    """Hash every source and prompt file of the package, so a record identifies its code.

    Unlike a revision, this also changes when a file was edited and not committed, and
    it exists for an installed copy. Line endings are normalized so the value is the
    same on every system.
    """
    digest = hashlib.sha256()
    files = sorted(
        path
        for path in package.rglob("*")
        if path.is_file() and not SKIPPED_DIRECTORIES.intersection(path.relative_to(package).parts)
    )
    for path in files:
        digest.update(path.relative_to(package).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    return digest.hexdigest()


def read_line(path: Path) -> str | None:
    """Return a small text file's first line, or None if the file is absent."""
    if not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[0].strip() if lines else None


def packed_reference(directory: Path, name: str) -> str | None:
    """Look a reference up in the file where the version-control system packs them."""
    packed = directory / "packed-refs"
    if not packed.is_file():
        return None
    for line in packed.read_text(encoding="utf-8").splitlines():
        revision, _, reference = line.partition(" ")
        if reference.strip() == name:
            return revision
    return None


def code_revision(start: Path = PACKAGE_DIRECTORY) -> str | None:
    """Return the checked-out commit of the checkout holding `start`, if there is one.

    The answer is read from the checkout's own files, so no program is started. It is
    None for an installed copy, and it says nothing about edits that were not committed;
    `source_fingerprint` covers those.
    """
    for directory in (start, *start.parents):
        marker = directory / GIT_DIRECTORY
        if marker.is_dir():
            return revision_in(marker)
        linked = read_line(marker)
        if linked is not None and linked.startswith(LINKED_DIRECTORY):
            return revision_in((directory / linked.removeprefix(LINKED_DIRECTORY)).resolve())
    return None


def revision_in(git_directory: Path) -> str | None:
    """Resolve the current commit from a version-control directory."""
    head = read_line(git_directory / "HEAD")
    if head is None:
        return None
    if not head.startswith(SYMBOLIC_REFERENCE):
        return head if len(head) == REVISION_LENGTH else None
    name = head.removeprefix(SYMBOLIC_REFERENCE)
    shared = read_line(git_directory / "commondir")
    places = [git_directory]
    if shared is not None:
        places.append((git_directory / shared).resolve())
    for place in places:
        revision = read_line(place / name) or packed_reference(place, name)
        if revision is not None:
            return revision
    return None
