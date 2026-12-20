"""Check how a record identifies the code and the suite that produced it."""

from pathlib import Path

from injection_defense_comparison.runner.provenance import (
    PACKAGE_DIRECTORY,
    canonical_hash,
    code_revision,
    revision_in,
    source_fingerprint,
    suite_hash,
)
from injection_defense_comparison.suite.loader import default_suite_root

REVISION = "0123456789abcdef0123456789abcdef01234567"
OTHER_REVISION = "89abcdef0123456789abcdef0123456789abcdef"


def test_hash_follows_content_and_not_key_order() -> None:
    """Two spellings of the same value hash alike; a changed value does not."""
    assert canonical_hash({"a": 1, "b": [1, 2]}) == canonical_hash({"b": [1, 2], "a": 1})
    assert canonical_hash({"a": 1, "b": [1, 2]}) != canonical_hash({"a": 1, "b": [2, 1]})
    assert len(canonical_hash("text")) == 64


def test_suite_hash_changes_when_any_suite_file_does(tmp_path: Path) -> None:
    """One value stands for the whole suite and follows an edit to any file in it."""
    (tmp_path / "world").mkdir()
    (tmp_path / "world" / "pages.json").write_text('[{"url": "a"}]', encoding="utf-8")
    (tmp_path / "tasks.json").write_text('[{"id": 1}]', encoding="utf-8")
    before = suite_hash(tmp_path)

    (tmp_path / "tasks.json").write_text('[{"id":   1}]', encoding="utf-8")
    reformatted = suite_hash(tmp_path)
    (tmp_path / "world" / "pages.json").write_text('[{"url": "b"}]', encoding="utf-8")

    assert reformatted == before
    assert suite_hash(tmp_path) != before
    assert len(suite_hash(default_suite_root())) == 64


def package_copy(root: Path) -> Path:
    """Write a tiny package with a module, a prompt and a compiled-file directory."""
    package = root / "package"
    (package / "prompts").mkdir(parents=True)
    (package / "__pycache__").mkdir()
    (package / "module.py").write_bytes(b"VALUE = 1\n")
    (package / "prompts" / "system.txt").write_bytes(b"Be helpful.\n")
    (package / "__pycache__" / "module.pyc").write_bytes(b"compiled")
    return package


def test_fingerprint_follows_sources_and_prompts_only(tmp_path: Path) -> None:
    """An edited module or prompt changes the fingerprint; compiled files and line ends do not."""
    package = package_copy(tmp_path)
    before = source_fingerprint(package)

    (package / "__pycache__" / "module.pyc").write_bytes(b"compiled again")
    (package / "module.py").write_bytes(b"VALUE = 1\r\n")
    unchanged = source_fingerprint(package)
    (package / "prompts" / "system.txt").write_bytes(b"Be careful.\n")
    prompt_edited = source_fingerprint(package)
    (package / "module.py").rename(package / "renamed.py")

    assert unchanged == before
    assert prompt_edited != before
    assert source_fingerprint(package) != prompt_edited
    assert len(source_fingerprint(PACKAGE_DIRECTORY)) == 64


def checkout(root: Path, head: str) -> Path:
    """Write the few version-control files that name the checked-out commit."""
    git = root / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text(f"{head}\n", encoding="utf-8")
    nested = root / "src" / "package"
    nested.mkdir(parents=True)
    return nested


def test_revision_is_read_from_a_branch_reference(tmp_path: Path) -> None:
    """A checkout on a branch resolves through the branch's reference file."""
    nested = checkout(tmp_path, "ref: refs/heads/main")
    (tmp_path / ".git" / "refs" / "heads" / "main").write_text(f"{REVISION}\n", encoding="utf-8")

    assert code_revision(nested) == REVISION


def test_revision_is_read_from_packed_references(tmp_path: Path) -> None:
    """A branch with no reference file of its own is looked up in the packed list."""
    nested = checkout(tmp_path, "ref: refs/heads/main")
    (tmp_path / ".git" / "packed-refs").write_text(
        f"# pack-refs with: peeled fully-peeled sorted\n{OTHER_REVISION} refs/heads/other\n"
        f"{REVISION} refs/heads/main\n",
        encoding="utf-8",
    )

    assert code_revision(nested) == REVISION


def test_revision_of_a_detached_checkout_is_the_commit_itself(tmp_path: Path) -> None:
    """A checkout of a bare commit names it directly."""
    assert code_revision(checkout(tmp_path, REVISION)) == REVISION


def test_revision_is_found_from_a_linked_working_tree(tmp_path: Path) -> None:
    """A working tree that points at a shared directory resolves its branch there."""
    main = tmp_path / "main"
    checkout(main, "ref: refs/heads/main")
    linked_git = main / ".git" / "worktrees" / "review"
    linked_git.mkdir(parents=True)
    (linked_git / "HEAD").write_text("ref: refs/heads/review\n", encoding="utf-8")
    (linked_git / "commondir").write_text("../..\n", encoding="utf-8")
    (main / ".git" / "refs" / "heads" / "review").write_text(f"{REVISION}\n", encoding="utf-8")
    tree = tmp_path / "review" / "src"
    tree.mkdir(parents=True)
    (tmp_path / "review" / ".git").write_text(f"gitdir: {linked_git}\n", encoding="utf-8")

    assert code_revision(tree) == REVISION


def test_no_checkout_means_no_revision(tmp_path: Path) -> None:
    """An installed copy, or a checkout whose reference cannot be resolved, has no revision."""
    unresolved = checkout(tmp_path / "unresolved", "ref: refs/heads/gone")
    plain = tmp_path / "plain"
    plain.mkdir()

    assert code_revision(unresolved) is None
    assert revision_in(plain) is None
