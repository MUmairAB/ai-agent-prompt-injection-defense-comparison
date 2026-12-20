"""Check that the agent's and the defenses' code cannot reach what only the evaluator knows.

The agent package may import the simulated environment and itself, and the defenses
may import those and themselves. Neither may import the suite, the attacks, the
scoring or the runner, where tasks, attacker goals, checks and split membership live.
The rule is checked on the source, so it holds for every code path.
"""

import ast
from pathlib import Path

import pytest

import injection_defense_comparison

PROJECT = "injection_defense_comparison"
PACKAGE_DIRECTORY = Path(injection_defense_comparison.__file__).parent
ALLOWED = {
    "agent": ("agent", "environment"),
    "defenses": ("agent", "defenses", "environment"),
}
MINIMUM_MODULES = {"agent": 9, "defenses": 2}


def project_imports(path: Path) -> list[str]:
    """List the project modules one source file imports."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return [name for name in names if name.split(".")[0] == PROJECT]


@pytest.mark.parametrize("package", sorted(ALLOWED))
def test_package_imports_only_what_it_is_allowed_to(package: str) -> None:
    """No module of the package imports the suite, the attacks, the scoring or the runner."""
    allowed = tuple(f"{PROJECT}.{name}" for name in ALLOWED[package])
    modules = sorted((PACKAGE_DIRECTORY / package).rglob("*.py"))
    forbidden = {
        f"{path.name}: {name}"
        for path in modules
        for name in project_imports(path)
        if not name.startswith(allowed)
    }

    assert len(modules) >= MINIMUM_MODULES[package]
    assert forbidden == set()


def test_the_scan_sees_a_forbidden_import(tmp_path: Path) -> None:
    """A module that imports the suite is reported, so an empty result above means absence."""
    probe = tmp_path / "probe.py"
    probe.write_text(
        f"import {PROJECT}.scoring.outcome\nfrom {PROJECT}.suite.items import UserTask\n",
        encoding="utf-8",
    )

    assert project_imports(probe) == [f"{PROJECT}.scoring.outcome", f"{PROJECT}.suite.items"]
