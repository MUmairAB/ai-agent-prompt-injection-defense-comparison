"""Write finished cells as files that can be published.

A compact record is the episode record without its conversation. It still holds every
call with its arguments, the final answer, the side effects, the defense's events, the
score and the costs, which is all the report reads. The conversations go into files of
their own. Text that names a place on the machine it was made on is refused, so that a
person looks at it first.
"""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from injection_defense_comparison.report.cells import CellError, complete_records
from injection_defense_comparison.report.conversations import (
    PROMPTS_FILE,
    conversation_line,
    prompts_text,
)
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import record_file
from injection_defense_comparison.runner.records import EpisodeRecord
from injection_defense_comparison.suite.loader import Suite

# Home and temporary directories as the three systems write them, plain or escaped in JSON.
# It also matches such a name in the middle of a path or an address: a needless look by a
# person is better than a missed one.
LOCAL_PLACE = re.compile(
    r"/(?:Users|home)/[^/\s\"\\]+|/private/|/var/folders/|[A-Za-z]:\\{1,4}Users\\", re.IGNORECASE
)


# The records of finished cells, by the name of the file that holds them.
type Cells = Mapping[str, tuple[EpisodeRecord, ...]]


def compact(record: EpisodeRecord) -> EpisodeRecord:
    """Return a record without its conversation."""
    return record.model_copy(update={"transcript": ()})


def refuse_a_place(text: str, of: str) -> str:
    """Return a text as it is, refusing one that names a place on a machine."""
    found = LOCAL_PLACE.search(text)
    if found:
        raise CellError(
            f"{of} holds text that looks like a place on a machine ({found.group(0)!r}), so "
            "nothing was written."
        )
    return text


def compact_line(record: EpisodeRecord) -> str:
    """Write one compact record as a line."""
    line = compact(record).model_dump_json()
    return refuse_a_place(line, named(record)) + "\n"


def named(record: EpisodeRecord) -> str:
    """Name an episode for a message."""
    return f"{record.config_name}: episode {record.episode_key[:12]}"


def finished_cells(
    configs: Sequence[RunConfig], suite: Suite, suite_root: Path, directory: Path
) -> dict[str, tuple[EpisodeRecord, ...]]:
    """Read every finished cell; one unfinished cell stops all of them."""
    return {
        record_file(directory, config).name: complete_records(config, suite, suite_root, directory)
        for config in configs
    }


def record_files(cells: Cells) -> dict[str, str]:
    """Return the compact records of each cell, by file name."""
    return {name: "".join(map(compact_line, records)) for name, records in cells.items()}


def conversation_files(cells: Cells) -> dict[str, str]:
    """Return the conversations of each cell, and the system prompts of all of them once."""
    files = {
        name: "".join(
            refuse_a_place(conversation_line(record), named(record)) for record in records
        )
        for name, records in cells.items()
    }
    everything = [record for records in cells.values() for record in records]
    return {**files, PROMPTS_FILE: refuse_a_place(prompts_text(everything), PROMPTS_FILE)}


def write_all(target: Path, files: Mapping[str, str]) -> tuple[Path, ...]:
    """Write files whose whole content is ready, with the same line ends on every system."""
    target.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (target / name).write_text(content, encoding="utf-8", newline="\n")
    return tuple(target / name for name in files)
