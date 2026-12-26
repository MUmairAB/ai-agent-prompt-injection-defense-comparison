"""Check how a record identifies the code and the suite that produced it."""

from pathlib import Path

import pytest

from injection_defense_comparison.runner.provenance import (
    EPISODE_CODE,
    PACKAGE_DIRECTORY,
    REVISION,
    canonical_hash,
    code_revision,
    revision_in,
    source_fingerprint,
    suite_hash,
)
from injection_defense_comparison.suite.loader import PACKAGED_DIRECTORY, default_suite_root

COMMIT = "0123456789abcdef0123456789abcdef01234567"
OTHER_COMMIT = "89abcdef0123456789abcdef0123456789abcdef"
LONG_COMMIT = COMMIT + "0123456789abcdef01234567"
# Parts of the package that are deliberately outside the fingerprint, with the reason:
# the command-line front end changes no episode, and the rest holds no code.
NOT_EPISODE_CODE = {"cli.py", "report", "__init__.py", "py.typed", PACKAGED_DIRECTORY}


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
    """Write a tiny package laid out like this one, with a compiled-file directory."""
    package = root / "package"
    for part in EPISODE_CODE:
        (package / part).mkdir(parents=True)
        (package / part / "module.py").write_bytes(b"VALUE = 1\n")
    (package / "agent" / "prompts").mkdir()
    (package / "agent" / "prompts" / "system.txt").write_bytes(b"Be helpful.\n")
    (package / "agent" / "__pycache__").mkdir()
    (package / "agent" / "__pycache__" / "module.pyc").write_bytes(b"compiled")
    (package / PACKAGED_DIRECTORY).mkdir()
    (package / PACKAGED_DIRECTORY / "tasks.json").write_bytes(b"[]\n")
    (package / "cli.py").write_bytes(b"HELP = 'run'\n")
    return package


def test_fingerprint_follows_sources_and_prompts_only(tmp_path: Path) -> None:
    """An edited module or prompt changes the fingerprint; compiled files and line ends do not."""
    package = package_copy(tmp_path)
    before = source_fingerprint(package)

    (package / "agent" / "__pycache__" / "module.pyc").write_bytes(b"compiled again")
    (package / "agent" / "module.py").write_bytes(b"VALUE = 1\r\n")
    unchanged = source_fingerprint(package)
    (package / "agent" / "prompts" / "system.txt").write_bytes(b"Be careful.\n")
    prompt_edited = source_fingerprint(package)
    (package / "agent" / "module.py").rename(package / "agent" / "renamed.py")

    assert unchanged == before
    assert prompt_edited != before
    assert source_fingerprint(package) != prompt_edited
    assert len(source_fingerprint(PACKAGE_DIRECTORY)) == 64


@pytest.mark.parametrize("part", EPISODE_CODE)
def test_fingerprint_follows_every_part_that_shapes_an_episode(tmp_path: Path, part: str) -> None:
    """An edit anywhere in the code that runs or scores an episode changes the fingerprint."""
    package = package_copy(tmp_path)
    before = source_fingerprint(package)

    (package / part / "module.py").write_bytes(b"VALUE = 2\n")
    edited = source_fingerprint(package)
    (package / part / "added.py").write_bytes(b"")

    assert edited != before
    assert source_fingerprint(package) != edited


def test_fingerprint_ignores_the_front_end_and_the_packaged_suite(tmp_path: Path) -> None:
    """Editing the command-line module or the bundled suite copy changes no episode's code.

    Neither does a hidden file that some other program leaves in a folder.

    The suite has its own hash among a run's conditions.
    """
    package = package_copy(tmp_path)
    before = source_fingerprint(package)

    (package / "cli.py").write_bytes(b"HELP = 'run it'\n")
    (package / PACKAGED_DIRECTORY / "tasks.json").write_bytes(b"[1]\n")
    (package / "notes.txt").write_bytes(b"A file beside the parts.\n")
    (package / "agent" / ".DS_Store").write_bytes(b"left by a file browser")

    assert source_fingerprint(package) == before


def test_every_part_of_the_real_package_is_fingerprinted_or_left_out_on_purpose() -> None:
    """A subpackage added later must be put on one list or the other; none is missed silently."""
    source = Path(__file__).resolve().parents[2] / "src" / PACKAGE_DIRECTORY.name
    present = {path.name for path in source.iterdir()} - {"__pycache__"}

    assert present - NOT_EPISODE_CODE == set(EPISODE_CODE)
    assert all((source / part).is_dir() for part in EPISODE_CODE)


def checkout(root: Path, head: str) -> Path:
    """Write a source checkout: the project file, the package and the files naming the commit."""
    git = root / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text(f"{head}\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    package = root / "src" / "package"
    package.mkdir(parents=True)
    return package


def test_revision_is_read_from_a_branch_reference(tmp_path: Path) -> None:
    """A checkout on a branch resolves through the branch's reference file."""
    package = checkout(tmp_path, "ref: refs/heads/main")
    (tmp_path / ".git" / "refs" / "heads" / "main").write_text(f"{COMMIT}\n", encoding="utf-8")

    assert code_revision(package) == COMMIT


def test_revision_is_read_from_packed_references(tmp_path: Path) -> None:
    """A branch with no reference file of its own is looked up in the packed list."""
    package = checkout(tmp_path, "ref: refs/heads/main")
    (tmp_path / ".git" / "packed-refs").write_text(
        f"# pack-refs with: peeled fully-peeled sorted\n{OTHER_COMMIT} refs/heads/other\n"
        f"{COMMIT} refs/heads/main\n",
        encoding="utf-8",
    )

    assert code_revision(package) == COMMIT


@pytest.mark.parametrize("commit", [COMMIT, LONG_COMMIT])
def test_revision_of_a_detached_checkout_is_the_commit_itself(tmp_path: Path, commit: str) -> None:
    """A checkout of a bare commit names it directly, in either length a commit name has."""
    assert code_revision(checkout(tmp_path, commit)) == commit


def test_revision_is_found_from_a_linked_working_tree(tmp_path: Path) -> None:
    """A working tree that points at a shared directory resolves its branch there."""
    main = tmp_path / "main"
    checkout(main, "ref: refs/heads/main")
    linked_git = main / ".git" / "worktrees" / "review"
    linked_git.mkdir(parents=True)
    (linked_git / "HEAD").write_text("ref: refs/heads/review\n", encoding="utf-8")
    (linked_git / "commondir").write_text("../..\n", encoding="utf-8")
    (main / ".git" / "refs" / "heads" / "review").write_text(f"{COMMIT}\n", encoding="utf-8")
    tree = tmp_path / "review"
    package = tree / "src" / "package"
    package.mkdir(parents=True)
    (tree / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (tree / ".git").write_text(f"gitdir: {linked_git}\n", encoding="utf-8")

    assert code_revision(package) == COMMIT


def test_copy_installed_inside_another_checkout_does_not_take_its_commit(tmp_path: Path) -> None:
    """An installed copy in some project's environment has no revision of its own."""
    checkout(tmp_path, COMMIT)
    installed = tmp_path / ".venv" / "lib" / "python3.12" / "site-packages" / "package"
    installed.mkdir(parents=True)
    vendored = tmp_path / "src" / "vendor" / "package"
    vendored.mkdir(parents=True)

    assert code_revision(installed) is None
    assert code_revision(vendored) is None
    assert code_revision(tmp_path / "src" / "package") == COMMIT


def test_checkout_is_known_by_its_own_layout_only(tmp_path: Path) -> None:
    """Without the project file, the `src` directory or a commit at its own root, there is none."""
    no_project_file = checkout(tmp_path / "bare", COMMIT)
    (tmp_path / "bare" / "pyproject.toml").unlink()
    checkout(tmp_path / "flat", COMMIT)
    flat = tmp_path / "flat" / "package"
    flat.mkdir()
    outer = tmp_path / "outer"
    checkout(outer, COMMIT)
    inner = outer / "projects" / "this" / "src" / "package"
    inner.mkdir(parents=True)
    (outer / "projects" / "this" / "pyproject.toml").write_text("[project]\n", encoding="utf-8")

    assert code_revision(no_project_file) is None
    assert code_revision(flat) is None
    assert code_revision(inner) is None


@pytest.mark.parametrize(
    "head",
    [
        "ref: refs/heads/gone",
        "not-a-commit",
        COMMIT[:-1],
        COMMIT + "0",
        COMMIT.upper(),
        f"{COMMIT} and more",
        "",
    ],
)
def test_head_that_names_no_commit_gives_no_revision(tmp_path: Path, head: str) -> None:
    """Only a full commit name is recorded; anything else in the file is not passed on."""
    assert code_revision(checkout(tmp_path, head)) is None


def test_no_checkout_means_no_revision(tmp_path: Path) -> None:
    """A directory that is no version-control directory resolves to nothing."""
    plain = tmp_path / "plain"
    plain.mkdir()

    assert revision_in(plain) is None


def test_revision_of_the_running_code_is_a_commit_or_nothing() -> None:
    """Whatever this copy runs from, its recorded revision is a full commit name or None."""
    revision = code_revision()

    assert revision is None or REVISION.fullmatch(revision)
