"""Check that one record file has one writer at a time, across processes."""

import subprocess
import sys
from pathlib import Path

import pytest

from injection_defense_comparison.runner.locking import lock_file, sole_writer
from injection_defense_comparison.runner.records import RecordFileError

# A second process that takes the lock, says so, and holds it until its input closes.
HOLDER = """
import sys
from pathlib import Path

from injection_defense_comparison.runner.locking import sole_writer

with sole_writer(Path(sys.argv[1])):
    print("held", flush=True)
    sys.stdin.read()
"""


def start_holder(record_path: Path) -> subprocess.Popen[str]:
    """Start a process that holds the record file's lock, and wait until it does."""
    process = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(record_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    assert process.stdout.readline().strip() == "held"
    return process


def can_be_taken(record_path: Path) -> bool:
    """Say whether the lock is free, by taking it and giving it back."""
    try:
        with sole_writer(record_path):
            return True
    except RecordFileError:
        return False


def test_lock_held_by_another_process_is_refused_until_that_process_ends(tmp_path: Path) -> None:
    """A second run started while the first is alive is told so, and may start afterwards."""
    path = tmp_path / "run.jsonl"
    process = start_holder(path)
    try:
        with (
            pytest.raises(RecordFileError, match=r"Another run is writing run\.jsonl"),
            sole_writer(path),
        ):
            pass
    finally:
        process.communicate("")

    assert process.returncode == 0
    assert can_be_taken(path)


def test_lock_of_a_process_that_was_killed_is_free_again(tmp_path: Path) -> None:
    """A run that dies without cleaning up leaves nothing to unlock by hand."""
    path = tmp_path / "run.jsonl"
    process = start_holder(path)
    held = not can_be_taken(path)

    process.kill()
    process.communicate()

    assert held
    assert can_be_taken(path)


def test_lock_is_refused_within_one_process_and_free_after_the_block(tmp_path: Path) -> None:
    """Holding the lock twice is refused, and leaving the block gives it back."""
    path = tmp_path / "run.jsonl"

    with sole_writer(path):
        held = not can_be_taken(path)

    assert held
    assert can_be_taken(path)


def test_lock_is_given_back_when_the_run_fails(tmp_path: Path) -> None:
    """An error or an interruption inside the block does not leave the file locked."""
    path = tmp_path / "run.jsonl"

    for failure in (RuntimeError("boom"), KeyboardInterrupt()):
        with pytest.raises(type(failure)), sole_writer(path):
            raise failure

    assert can_be_taken(path)


def test_each_record_file_has_its_own_lock(tmp_path: Path) -> None:
    """Two configurations in one directory can run at the same time."""
    first, second = tmp_path / "first.jsonl", tmp_path / "second.jsonl"

    with sole_writer(first):
        other_is_free = can_be_taken(second)

    assert other_is_free
    assert lock_file(first) == tmp_path / "first.jsonl.lock"
    assert lock_file(first) != lock_file(second)
    assert not first.exists()
