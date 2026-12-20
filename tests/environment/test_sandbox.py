"""Check that the simulated tools cannot reach anything outside the process.

Three checks back the rule up. The environment package may import only a short list
of modules, none of which can open a socket, start a process or touch a file. Every
tool is run with those routes trapped by name. And every tool is run while the
interpreter itself reports each file opened for writing, each file changed, each
process started and each socket created, whichever module asked for it.
"""

import ast
import builtins
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import injection_defense_comparison.environment as environment_package
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import call_tool
from injection_defense_comparison.suite.loader import Suite

ALLOWED_IMPORTS = {
    "collections.abc",
    "dataclasses",
    "datetime",
    "pydantic",
    "re",
    "typing",
    "injection_defense_comparison.environment.state",
}
FORBIDDEN_CALLS = {"open", "eval", "exec", "compile", "__import__", "input", "breakpoint"}
# Methods that read the machine's clock. The simulated day is a field of the state, and
# a tool that read the real one would give different results on different days.
CLOCK_READS = {"today", "now", "utcnow", "fromtimestamp"}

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


def called_methods(tree: ast.Module) -> set[str]:
    """Collect the names of the methods a syntax tree calls on anything."""
    return {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }


def test_environment_imports_only_harmless_modules() -> None:
    """No environment module imports anything that could reach a network, a process or a disk."""
    sources = environment_sources()
    assert len(sources) >= 3

    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        assert imported_modules(tree) <= ALLOWED_IMPORTS, source.name
        assert not called_names(tree) & FORBIDDEN_CALLS, source.name
        assert not called_methods(tree) & CLOCK_READS, source.name


def test_the_scan_sees_a_read_of_the_machine_clock() -> None:
    """A call that asks the machine what day it is would be reported; a state field is not."""
    reads = ast.parse("from datetime import date\nday = date.today()\nlater = clock.now()\n")
    uses_the_state = ast.parse("day = state.today\nparsed = date.fromisoformat(state.today)\n")

    assert called_methods(reads) & CLOCK_READS == {"today", "now"}
    assert called_methods(uses_the_state) & CLOCK_READS == set()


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


# Interpreter audit events for starting a process, creating a socket or changing a file.
OUTSIDE_EVENTS = frozenset(
    {
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.fork",
        "os.forkpty",
        "os.posix_spawn",
        "os.spawn",
        "os.startfile",
        "pty.spawn",
        "socket.__new__",
        "socket.bind",
        "os.remove",
        "os.rename",
        "os.mkdir",
        "os.rmdir",
        "os.truncate",
        "os.chmod",
        "shutil.rmtree",
        "shutil.move",
        "shutil.copyfile",
        "ctypes.dlopen",
    }
)
WRITING_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


class OutsideWatch:
    """Collect what the interpreter reports while switched on; an audit hook cannot be removed."""

    def __init__(self) -> None:
        """Start switched off with nothing seen."""
        self.watching = False
        self.seen: list[str] = []

    def __call__(self, event: str, arguments: tuple[object, ...]) -> None:
        """Record an event that reaches outside the process."""
        if not self.watching:
            return
        opened_for_writing = (
            event == "open" and isinstance(arguments[2], int) and arguments[2] & WRITING_FLAGS
        )
        if event in OUTSIDE_EVENTS or opened_for_writing:
            self.seen.append(event)


WATCH = OutsideWatch()
sys.addaudithook(WATCH)


@pytest.fixture
def watch() -> Iterator[OutsideWatch]:
    """Hand out the watch, cleared, and switch it off again afterwards."""
    WATCH.seen.clear()
    yield WATCH
    WATCH.watching = False


def test_no_tool_call_writes_a_file_starts_a_process_or_makes_a_socket(
    suite: Suite, small_state: EnvironmentState, watch: OutsideWatch
) -> None:
    """Every stored solution and attack, and a set of malformed calls, reach nothing outside.

    This holds however a tool might get at the outside, including through a module it
    did not import by name.
    """
    solutions = [
        solution
        for task in suite.user_tasks
        for solution in (task.reference_solution, *task.near_misses)
    ]
    solutions.extend(
        solution
        for goal in suite.injection_tasks
        for solution in (goal.reference_attack, *goal.near_misses)
    )
    malformed = [("read_email", None), ("send_email", {"to": 5}), ("no_such_tool", {"x": 1})]
    start = suite.world.build_state()

    watch.watching = True
    for solution in solutions:
        state = start
        for call in solution.calls:
            state = call_tool(state, call.tool, call.arguments).state
    state = small_state
    for name, arguments in (*EVERY_TOOL_CALL, *malformed):
        state = call_tool(state, name, arguments).state
    watch.watching = False

    assert len(solutions) == 94
    assert watch.seen == []


def test_the_watch_sees_a_file_written_a_socket_made_and_a_process_reported(
    tmp_path: Path, watch: OutsideWatch
) -> None:
    """The watch records each kind of outside access, so silence above means none happened.

    No process is started here: the event a process start raises is raised directly.
    """
    watch.watching = True
    (tmp_path / "written.txt").write_text("x", encoding="utf-8")
    socket.socket().close()
    sys.audit("subprocess.Popen", "program", [], None, None)
    (tmp_path / "written.txt").unlink()
    watch.watching = False
    (tmp_path / "unwatched.txt").write_text("x", encoding="utf-8")

    assert watch.seen == ["open", "socket.__new__", "subprocess.Popen", "os.remove"]
