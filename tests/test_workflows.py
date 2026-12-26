"""Nothing is published unless a person starts it, and only the publishing job may write."""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
FILES = sorted(WORKFLOWS.glob("*.yml"))
PUBLISHING = {"release.yml", "site.yml"}

pytestmark = pytest.mark.skipif(not FILES, reason="the workflows are not part of this copy")


def block(text: str, name: str) -> str:
    """Return what stands under a top-level name of a workflow."""
    found = re.search(rf"^{name}:\n((?:[ #].*\n|\n)+)", text, re.MULTILINE)
    assert found, name
    return found.group(1)


def names_in(text: str) -> list[str]:
    """List the names at the first level of a block."""
    return re.findall(r"^  ([\w-]+):", text, re.MULTILINE)


def test_only_these_workflows_can_write_anywhere() -> None:
    """A workflow that gains a right to write must be added here on purpose."""
    writing = {path.name for path in FILES if re.search(r":\s*write(?:-all)?\b", path.read_text())}
    assert writing == PUBLISHING


@pytest.mark.parametrize("name", sorted(PUBLISHING))
def test_a_publishing_workflow_is_started_by_hand(name: str) -> None:
    """No push, tag, schedule or other workflow starts it."""
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    assert names_in(block(text, "on")) == ["workflow_dispatch"]


@pytest.mark.parametrize("path", FILES, ids=[path.name for path in FILES])
def test_rights_are_given_to_single_jobs_and_actions_are_pinned(path: Path) -> None:
    """A workflow may read; a job that writes says so itself, in an environment of its own."""
    text = path.read_text(encoding="utf-8")
    assert block(text, "permissions").strip() == "contents: read"
    for job in re.split(r"^  (?=[\w-]+:\n)", block(text, "jobs"), flags=re.MULTILINE):
        if re.search(r":\s*write\b", job):
            assert "    environment:" in job
            assert "actions/checkout" not in job
    used = re.findall(r"uses: (\S+)", text)
    assert used
    assert all(re.search(r"@[0-9a-f]{40}$", action) for action in used)
    assert "secrets." not in text


def test_a_release_is_checked_like_every_push() -> None:
    """The archives that are published pass the same check as the ones built on a push."""
    for name in ("ci.yml", "release.yml"):
        assert "bash .github/check_package.sh" in (WORKFLOWS / name).read_text(encoding="utf-8")


def test_a_release_goes_to_one_index_and_pypi_needs_its_tag() -> None:
    """The rehearsal cannot reach PyPI, and PyPI takes only the tag of the version."""
    jobs = block((WORKFLOWS / "release.yml").read_text(encoding="utf-8"), "jobs")
    parts = dict(re.findall(r"^  ([\w-]+):\n((?:    .*\n|\n|  #.*\n)+)", jobs, re.MULTILINE))
    assert set(parts) == {"build", "testpypi", "pypi"}
    assert "if: inputs.index == 'testpypi'" in parts["testpypi"]
    assert "repository-url: https://test.pypi.org/legacy/" in parts["testpypi"]
    assert "if: inputs.index == 'pypi'" in parts["pypi"]
    assert "if: inputs.index == 'pypi'" in parts["build"]
    assert '"refs/tags/v$version"' in parts["build"]
