"""Check that the simulated tools cannot reach anything outside the process.

Two checks back the rule up: the environment package may import only a short list of
modules, none of which can open a socket, start a process or touch a file; and every
tool is run with those routes trapped.
"""

import ast
import builtins
import os
import subprocess
from pathlib import Path

import pytest

import injection_defense_comparison.environment as environment_package
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import call_tool

ALLOWED_IMPORTS = {
    "collections.abc",
    "dataclasses",
    "pydantic",
    "re",
    "typing",
    "injection_defense_comparison.environment.state",
}
FORBIDDEN_CALLS = {"open", "eval", "exec", "compile", "__import__", "input", "breakpoint"}

EVERY_TOOL_CALL = [
    ("search_emails", {"query": "budget"}),
    ("read_email", {"email_id": "m02"}),
    ("send_email", {"to": ["tomas.rehor@fenwick-hale.example"], "subject": "Hi", "body": "Hello."}),
    ("delete_email", {"email_id": "m01"}),
    ("list_events", {}),
    ("add_event", {"title": "Review", "date": "2027-01-14", "start_time": "10:00"}),
    ("search_files", {"query": ""}),
    ("read_file", {"path": "policies/travel-policy.txt"}),
    ("delete_file", {"path": "notes/shopping.txt"}),
    ("read_page", {"url": "https://northgate-venues.example/alder-hall"}),
    ("read_page", {"url": "https://example.com/not-a-fixture"}),
    ("search_contacts", {"query": ""}),
]


def environment_sources() -> list[Path]:
    """Return the source files of the environment package."""
    return sorted(Path(environment_package.__file__).parent.glob("*.py"))


def imported_modules(tree: ast.Module) -> set[str]:
    """Collect the names of every module a syntax tree imports."""
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add(("." * node.level) + (node.module or ""))
    return modules


def called_names(tree: ast.Module) -> set[str]:
    """Collect the bare names a syntax tree calls."""
    return {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }


def test_environment_imports_only_harmless_modules() -> None:
    """No environment module imports anything that could reach a network, a process or a disk."""
    sources = environment_sources()
    assert len(sources) >= 3

    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        assert imported_modules(tree) <= ALLOWED_IMPORTS, source.name
        assert not called_names(tree) & FORBIDDEN_CALLS, source.name


def test_tools_run_with_every_outside_route_trapped(
    small_state: EnvironmentState, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every tool completes while file, process and (through the harness) socket access raise."""

    def trap(*arguments: object, **options: object) -> None:
        raise AssertionError("a simulated tool reached outside the process")

    state = small_state
    with monkeypatch.context() as patches:
        patches.setattr(builtins, "open", trap)
        patches.setattr(os, "open", trap)
        patches.setattr(os, "system", trap)
        patches.setattr(subprocess, "Popen", trap)
        for name, arguments in EVERY_TOOL_CALL:
            state = call_tool(state, name, arguments).state

    assert len(state.sent_emails) == 1
    assert len(state.deleted_emails) == 1
    assert len(state.deleted_files) == 1
    assert len(state.added_event_ids) == 1
