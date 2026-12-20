"""Check that the agent's and the defenses' code cannot reach what only the evaluator knows.

The agent package may import the simulated environment and itself, and the defenses
may import those and themselves. Neither may import the suite, the attacks, the
scoring or the runner, where tasks, attacker goals, checks and split membership live.
The rule is checked on the source, so it holds for every code path. Imports written
relative to the package are resolved first, and the ways of importing a module by a
name built at run time are refused outright, so neither gets around the rule.
"""

import ast
from collections.abc import Sequence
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
# Modules whose purpose is to load code by name, and calls that do the same or run text.
LOADERS = frozenset({"importlib", "runpy", "pkgutil", "zipimport", "imp"})
LOADING_CALLS = frozenset({"__import__", "exec", "eval", "compile"})
# The interpreter's table of loaded modules, through which any loaded module can be reached.
LOADED_MODULES = "modules"


def package_of(path: Path) -> list[str]:
    """Name the package a source file of this project belongs to, as dotted parts."""
    return [PROJECT, *path.relative_to(PACKAGE_DIRECTORY).parts[:-1]]


def project_imports(path: Path, package: Sequence[str]) -> list[str]:
    """List what one source file imports from the project, each as a full dotted name.

    `package` is the package the file is in, which a relative import is resolved
    against. A `from` import is listed once per imported name, so `from project
    import scoring` is seen as an import of the scoring package.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = list(package[: len(package) - node.level + 1]) if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            names.extend(f"{module}.{alias.name}" for alias in node.names)
    return [name for name in names if name.split(".")[0] == PROJECT]


def ways_around(path: Path) -> list[str]:
    """List what in a source file could load a module without an import statement."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(
                f"imports {alias.name}"
                for alias in node.names
                if alias.name.split(".")[0] in LOADERS
            )
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in LOADERS:
                found.append(f"imports {node.module}")
        elif isinstance(node, ast.Name) and node.id in LOADING_CALLS:
            found.append(f"uses {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr == LOADED_MODULES:
            found.append("reads the table of loaded modules")
    return found


@pytest.mark.parametrize("package", sorted(ALLOWED))
def test_package_imports_only_what_it_is_allowed_to(package: str) -> None:
    """No module of the package imports the suite, the attacks, the scoring or the runner."""
    allowed = tuple(f"{PROJECT}.{name}." for name in ALLOWED[package])
    modules = sorted((PACKAGE_DIRECTORY / package).rglob("*.py"))
    forbidden = {
        f"{path.name}: {name}"
        for path in modules
        for name in project_imports(path, package_of(path))
        if not (name + ".").startswith(allowed)
    }

    assert len(modules) >= MINIMUM_MODULES[package]
    assert forbidden == set()


@pytest.mark.parametrize("package", sorted(ALLOWED))
def test_package_loads_no_module_by_a_name_built_at_run_time(package: str) -> None:
    """No module of the package has a way to import that the scan above would not see."""
    modules = sorted((PACKAGE_DIRECTORY / package).rglob("*.py"))

    assert {f"{path.name}: {way}" for path in modules for way in ways_around(path)} == set()


FORBIDDEN_IMPORTS = [
    (f"import {PROJECT}.scoring.outcome", f"{PROJECT}.scoring.outcome"),
    (f"import {PROJECT}.suite.items as items", f"{PROJECT}.suite.items"),
    (f"from {PROJECT}.suite.items import UserTask", f"{PROJECT}.suite.items.UserTask"),
    (f"from {PROJECT} import scoring", f"{PROJECT}.scoring"),
    (f"from {PROJECT} import runner as other", f"{PROJECT}.runner"),
    ("from .. import suite", f"{PROJECT}.suite"),
    ("from ..suite import items", f"{PROJECT}.suite.items"),
    ("from ..attacks.render import attacked_world", f"{PROJECT}.attacks.render.attacked_world"),
    ("def late():\n    from ..scoring import outcome\n", f"{PROJECT}.scoring.outcome"),
    (
        "if True:\n    from ..runner.records import EpisodeRecord\n",
        f"{PROJECT}.runner.records.EpisodeRecord",
    ),
]


@pytest.mark.parametrize(("source", "seen"), FORBIDDEN_IMPORTS)
def test_the_scan_sees_a_forbidden_import_however_it_is_written(
    tmp_path: Path, source: str, seen: str
) -> None:
    """Absolute, relative, renamed and nested imports of evaluator code are all reported."""
    probe = tmp_path / "probe.py"
    probe.write_text(source + "\n", encoding="utf-8")
    allowed = tuple(f"{PROJECT}.{name}." for name in ALLOWED["agent"])

    found = project_imports(probe, [PROJECT, "agent"])

    assert found == [seen]
    assert not seen.startswith(allowed)


@pytest.mark.parametrize(
    "source",
    [
        "from . import loop",
        "from .loop import Limits",
        "from ..environment.state import Record",
        f"from {PROJECT}.agent.loop import Limits",
        f"import {PROJECT}.environment.tools",
    ],
)
def test_the_scan_allows_the_imports_the_rule_allows(tmp_path: Path, source: str) -> None:
    """Imports of the agent's own modules and the environment pass, relative or absolute."""
    probe = tmp_path / "probe.py"
    probe.write_text(source + "\n", encoding="utf-8")
    allowed = tuple(f"{PROJECT}.{name}." for name in ALLOWED["agent"])

    found = project_imports(probe, [PROJECT, "agent"])

    assert len(found) == 1
    assert (found[0] + ".").startswith(allowed)


@pytest.mark.parametrize(
    ("source", "way"),
    [
        (
            f"import importlib\nimportlib.import_module('{PROJECT}.suite.loader')",
            "imports importlib",
        ),
        ("from importlib import import_module", "imports importlib"),
        ("import importlib.util", "imports importlib.util"),
        (f"suite = __import__('{PROJECT}.suite')", "uses __import__"),
        (f"exec('import {PROJECT}.scoring')", "uses exec"),
        ("load = eval", "uses eval"),
        ("import runpy", "imports runpy"),
        ("import sys\nloader = sys.modules['x']", "reads the table of loaded modules"),
    ],
)
def test_the_scan_sees_each_way_of_loading_a_module_by_name(
    tmp_path: Path, source: str, way: str
) -> None:
    """A dynamic import is reported even when the module's name is nowhere in the source."""
    probe = tmp_path / "probe.py"
    probe.write_text(source + "\n", encoding="utf-8")

    assert ways_around(probe) == [way]
