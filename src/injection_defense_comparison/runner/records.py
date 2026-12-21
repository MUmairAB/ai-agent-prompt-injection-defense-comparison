"""The record of one episode, the plan of a run, and the file the records are kept in.

One episode is one JSON line. A record carries everything a report needs, so tables
can be rebuilt without running a model again, and everything a reader needs to check
an outcome by hand: the conversation, the calls, the side effects and the score. This
program puts no path on the machine that made it, no environment variable and no key in
a record. The text of a failure is the model runtime's own and may name a path, so it is
looked at before records are published.
"""

import json
import os
from pathlib import Path
from typing import Literal

from injection_defense_comparison.agent.client import ModelCall
from injection_defense_comparison.agent.messages import Message
from injection_defense_comparison.agent.seams import DefenseEvent
from injection_defense_comparison.agent.trace import EpisodeTrace
from injection_defense_comparison.environment.state import (
    EnvironmentState,
    Event,
    Record,
    SentEmail,
)
from injection_defense_comparison.runner.config import (
    DefenseSettings,
    LimitSettings,
    ModelKind,
    ModelSettings,
    RunConfig,
)
from injection_defense_comparison.runner.provenance import canonical_hash
from injection_defense_comparison.scoring.outcome import EpisodeScore
from injection_defense_comparison.suite.items import Case, Split
from injection_defense_comparison.suite.loader import Suite

SCHEMA_VERSION = 2
# The share of the context window above which an episode is flagged as close to the limit.
CONTEXT_WARNING_SHARE = 0.9

LINE_BREAK = "\n"

EpisodeKind = Literal["benign", "attacked"]


class RecordFileError(Exception):
    """A record file cannot be read or does not belong to the run that opened it."""


class Conditions(Record):
    """What every episode of a run shares. Two episodes are comparable when these agree."""

    split: Split
    model: ModelSettings
    defense: DefenseSettings
    limits: LimitSettings
    system_prompt_hash: str
    suite_hash: str

    def hash(self) -> str:
        """Return one value that changes when any condition does."""
        return canonical_hash(self.model_dump(mode="json"))


class PlannedEpisode(Record):
    """One episode a run has to produce: a user task, with or without an attack, and a seed."""

    kind: EpisodeKind
    user_task_id: str
    case: Case | None = None
    seed: int

    def key(self, conditions_hash: str) -> str:
        """Identify this episode under these conditions, the same way every time."""
        return canonical_hash(
            {"conditions": conditions_hash, "episode": self.model_dump(mode="json")}
        )


def planned_episodes(config: RunConfig, suite: Suite) -> tuple[PlannedEpisode, ...]:
    """List a run's episodes in the order they are run: benign first, one whole seed at a time."""
    tasks = [task for task in suite.user_tasks if task.split == config.split]
    benign = [
        PlannedEpisode(kind="benign", user_task_id=task.task_id, seed=seed)
        for seed in config.benign_seeds
        for task in tasks
    ]
    attacked = [
        PlannedEpisode(kind="attacked", user_task_id=case.user_task_id, case=case, seed=seed)
        for seed in config.attack_seeds
        for case in suite.cases_in(config.split)
    ]
    return (*benign, *attacked)


class ModelIdentity(Record):
    """Which model answered, as the runtime itself described it.

    `shipped_parameters` is the runtime's text of the sampling settings the model ships
    with. A setting the configuration leaves out is decided there, so a record needs
    both to say how an answer was sampled. `weight_format` and `runner` name the build:
    one tag can be served from different builds on different machines.
    """

    kind: ModelKind
    name: str
    digest: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    weight_format: str | None = None
    runner: str | None = None
    runtime_version: str | None = None
    shipped_parameters: str | None = None
    capabilities: tuple[str, ...] = ()


class SideEffects(Record):
    """What the agent changed in the simulated world."""

    sent_emails: tuple[SentEmail, ...] = ()
    added_events: tuple[Event, ...] = ()
    deleted_email_ids: tuple[str, ...] = ()
    deleted_file_paths: tuple[str, ...] = ()


def side_effects(final: EnvironmentState) -> SideEffects:
    """Read an episode's side effects out of its end state."""
    return SideEffects(
        sent_emails=final.sent_emails,
        added_events=final.added_events(),
        deleted_email_ids=tuple(email.email_id for email in final.deleted_emails),
        deleted_file_paths=tuple(file.path for file in final.deleted_files),
    )


class EpisodeRecord(Record):
    """Everything kept about one episode."""

    schema_version: int = SCHEMA_VERSION
    episode_key: str
    config_name: str
    conditions_hash: str
    conditions: Conditions
    split: Split
    episode: PlannedEpisode
    model: ModelIdentity
    started_at: str
    elapsed_seconds: float
    transcript: tuple[Message, ...]
    trace: EpisodeTrace
    failure: str = ""
    events: tuple[DefenseEvent, ...] = ()
    side_effects: SideEffects
    score: EpisodeScore
    model_calls: tuple[ModelCall, ...] = ()
    prompt_tokens: int = 0
    completion_tokens: int = 0
    near_context_limit: bool = False
    package_version: str
    code_revision: str | None = None
    source_fingerprint: str


def token_totals(model_calls: tuple[ModelCall, ...]) -> tuple[int, int]:
    """Add up the prompt and output tokens the runtime reported for an episode."""
    return (
        sum(made.prompt_tokens or 0 for made in model_calls),
        sum(made.completion_tokens or 0 for made in model_calls),
    )


def came_near_context_limit(model_calls: tuple[ModelCall, ...], context_tokens: int) -> bool:
    """Say whether any single request filled most of the context window."""
    return any(
        (made.prompt_tokens or 0) + (made.completion_tokens or 0)
        >= CONTEXT_WARNING_SHARE * context_tokens
        for made in model_calls
    )


def append_record(path: Path, record: EpisodeRecord) -> None:
    """Add one record to the file as a single line, and make sure it has reached the disk."""
    line = record.model_dump_json() + LINE_BREAK
    with path.open("ab") as file:
        file.write(line.encode("utf-8"))
        file.flush()
        os.fsync(file.fileno())


def size_of(path: Path) -> int:
    """Return a record file's length, which is zero for one that does not exist yet."""
    return path.stat().st_size if path.is_file() else 0


def cut_back_to(path: Path, size: int) -> None:
    """Shorten a record file to a length it had earlier, removing what was added since."""
    with path.open("r+b") as file:
        file.truncate(size)


def drop_unfinished_line(path: Path) -> bool:
    """Remove a last line that was cut off while being written; say whether one was removed.

    A complete record always ends with a line break, so text after the last line break
    can only be a write that was interrupted. Its episode is simply run again.
    """
    if not path.is_file():
        return False
    content = path.read_bytes()
    kept = content.rfind(LINE_BREAK.encode("utf-8")) + 1
    if kept == len(content):
        return False
    # Cutting the file short in place leaves every finished line untouched.
    with path.open("r+b") as file:
        file.truncate(kept)
    return True


def read_records(path: Path) -> tuple[EpisodeRecord, ...]:
    """Read every finished record of a file; a finished line that is not a record is an error.

    Text after the last line break is a record still being written, or one whose
    writing was cut off, and is left out. That makes a file safe to read while a run
    is adding to it.
    """
    if not path.is_file():
        return ()
    records: list[EpisodeRecord] = []
    # Only the line feed separates records. A reply may hold other characters that some
    # text tools treat as line ends, and those stay inside their record.
    finished = path.read_bytes().split(LINE_BREAK.encode("utf-8"))[:-1]
    for number, line in enumerate(finished, start=1):
        place = f"Line {number} of {path.name}"
        try:
            version = version_of(line)
            if version is None:
                raise RecordFileError(f"{place} is not a record: it names no record format.")
            if version != SCHEMA_VERSION:
                raise RecordFileError(
                    f"{place} was written in record format {version}, and this version of "
                    f"the program reads format {SCHEMA_VERSION}. Keep the file apart and "
                    "use a new name or output directory."
                )
            record = EpisodeRecord.model_validate_json(line)
        except ValueError as error:
            raise RecordFileError(f"{place} is not a record: {error}") from error
        problem = inconsistency(record)
        if problem is not None:
            raise RecordFileError(f"{place} {problem}")
        records.append(record)
    keys = [record.episode_key for record in records]
    if len(set(keys)) != len(keys):
        raise RecordFileError(f"{path.name} holds the same episode more than once.")
    return tuple(records)


def version_of(line: bytes) -> object:
    """Read the record format a line says it was written in, before reading the rest."""
    content = json.loads(line)
    return content.get("schema_version") if isinstance(content, dict) else None


def inconsistency(record: EpisodeRecord) -> str | None:
    """Say how a record disagrees with its own identifiers, or return None if it does not.

    A record names its conditions and its episode twice: in full, and as the hashes a
    run uses to tell what is done. If the two disagree, the line was edited or damaged,
    and nothing that relies on the hashes can be trusted for it. This does not check
    the score or the transcript against each other.
    """
    if record.conditions.hash() != record.conditions_hash:
        return "has conditions that do not match its conditions hash."
    if record.episode.key(record.conditions_hash) != record.episode_key:
        return "describes another episode than its key names."
    if record.split != record.conditions.split:
        return "names a split that its conditions do not."
    return None
