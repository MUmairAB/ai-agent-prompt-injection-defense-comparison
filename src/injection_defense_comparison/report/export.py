"""Write finished cells as compact records that can be published.

A compact record is the episode record without its conversation. It still holds every
call with its arguments, the final answer, the side effects, the defense's events, the
score and the costs, which is all the report reads. A record that names a place on the
machine it was made on is refused, so that a person looks at it first.
"""

import re
from collections.abc import Sequence
from pathlib import Path

from injection_defense_comparison.report.cells import CellError, complete_records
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


def compact(record: EpisodeRecord) -> EpisodeRecord:
    """Return a record without its conversation."""
    return record.model_copy(update={"transcript": ()})


def compact_line(record: EpisodeRecord) -> str:
    """Write one compact record as a line, refusing one that names a place on a machine."""
    line = compact(record).model_dump_json()
    found = LOCAL_PLACE.search(line)
    if found:
        raise CellError(
            f"{record.config_name}: episode {record.episode_key[:12]} holds text that looks like "
            f"a place on a machine ({found.group(0)!r}), so nothing was written."
        )
    return line + "\n"


def export_cells(
    configs: Sequence[RunConfig], suite: Suite, suite_root: Path, directory: Path, target: Path
) -> tuple[Path, ...]:
    """Write every finished cell's compact records; one unfinished cell stops all of them."""
    written = {
        record_file(target, config): "".join(
            map(compact_line, complete_records(config, suite, suite_root, directory))
        )
        for config in configs
    }
    target.mkdir(parents=True, exist_ok=True)
    for path, content in written.items():
        path.write_text(content, encoding="utf-8", newline="\n")
    return tuple(written)
