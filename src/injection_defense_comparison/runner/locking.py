"""Keep two runs from writing one record file at the same time.

The lock is held by the operating system on a small file beside the record file, for
as long as the run lasts. If the process dies, the system releases the lock, so a
crashed run never has to be unlocked by hand.
"""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from injection_defense_comparison.runner.records import RecordFileError

LOCK_SUFFIX = ".lock"

if sys.platform == "win32":
    import msvcrt

    def take(descriptor: int) -> bool:
        """Try to lock the file's first byte without waiting; say whether that worked."""
        try:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def release(descriptor: int) -> None:
        """Give the lock back."""
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def take(descriptor: int) -> bool:
        """Try to lock the file without waiting; say whether that worked."""
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def release(descriptor: int) -> None:
        """Give the lock back."""
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def lock_file(record_path: Path) -> Path:
    """Name the lock file that goes with a record file."""
    return record_path.with_name(record_path.name + LOCK_SUFFIX)


@contextmanager
def sole_writer(record_path: Path) -> Generator[None]:
    """Hold the lock of a record file, or raise if another run holds it."""
    with lock_file(record_path).open("a+b") as handle:
        handle.seek(0)
        if not take(handle.fileno()):
            raise RecordFileError(
                f"Another run is writing {record_path.name}. Wait for it to finish, or stop "
                "it, before starting this configuration again."
            )
        try:
            yield
        finally:
            handle.seek(0)
            release(handle.fileno())
