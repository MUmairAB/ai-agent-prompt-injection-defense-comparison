"""Store what was said in published episodes beside their compact records, and read it back.

A record without its conversation is enough to count. A person who doubts a verdict needs
the conversation too. The same few system prompts open thousands of them, so each prompt is
written once, in a file of its own, and a message names the one it stands for.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import ValidationError

from injection_defense_comparison.agent.messages import Message
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.runner.provenance import canonical_hash
from injection_defense_comparison.runner.records import LINE_BREAK, EpisodeRecord

PROMPTS_FILE = "system-prompts.json"
# Enough of a hash to tell a few hundred prompts apart, and short enough to read.
PROMPT_NAME_LENGTH = 16


class StoredMessage(Message):
    """A message as it is published. A system message names its text in place of holding it."""

    prompt: str = ""


class Conversation(Record):
    """Everything said in one episode, found by the episode's key."""

    episode_key: str
    messages: tuple[StoredMessage, ...]


def prompt_name(content: str) -> str:
    """Name a system prompt by its text."""
    return canonical_hash(content)[:PROMPT_NAME_LENGTH]


def stored(message: Message) -> StoredMessage:
    """Return a message as it is published."""
    if message.role == "system":
        return StoredMessage(role="system", prompt=prompt_name(message.content))
    return StoredMessage(**dict(message))


def conversation_line(record: EpisodeRecord) -> str:
    """Write one episode's conversation as a line, leaving out every field that is empty."""
    if not record.transcript:
        raise CellError(
            f"{record.config_name}: episode {record.episode_key[:12]} holds no conversation."
        )
    said = Conversation(
        episode_key=record.episode_key, messages=tuple(map(stored, record.transcript))
    )
    return said.model_dump_json(exclude_defaults=True) + LINE_BREAK


def prompts_text(records: Sequence[EpisodeRecord]) -> str:
    """Write every system prompt of these episodes once, in an order that does not change."""
    prompts = {
        prompt_name(message.content): message.content
        for record in records
        for message in record.transcript
        if message.role == "system"
    }
    return json.dumps(prompts, ensure_ascii=False, indent=1, sort_keys=True) + LINE_BREAK


def read_prompts(directory: Path) -> dict[str, str]:
    """Read the system prompts that a directory's conversations name."""
    found = json.loads((directory / PROMPTS_FILE).read_text(encoding="utf-8"))
    changed = [name for name, content in found.items() if prompt_name(content) != name]
    if changed:
        raise CellError(f"{PROMPTS_FILE}: the text of {changed[0]} is not the one it was named by.")
    return found


def restored(message: StoredMessage, prompts: Mapping[str, str]) -> Message:
    """Return a message as it was said."""
    if message.role != "system":
        return Message(**{name: value for name, value in message if name != "prompt"})
    if message.prompt not in prompts:
        raise CellError(f"A conversation names a system prompt {message.prompt!r} that is missing.")
    return Message(role="system", content=prompts[message.prompt])


def read_conversations(path: Path) -> dict[str, tuple[Message, ...]]:
    """Read one cell's conversations, by the key of their episode."""
    prompts = read_prompts(path.parent)
    lines = path.read_text(encoding="utf-8").split(LINE_BREAK)[:-1]
    try:
        found = [Conversation.model_validate_json(line) for line in lines]
    except ValidationError as error:
        raise CellError(f"{path.name} holds a line that is not a conversation.") from error
    return {
        each.episode_key: tuple(restored(message, prompts) for message in each.messages)
        for each in found
    }


def with_conversations(records: Sequence[EpisodeRecord], path: Path) -> tuple[EpisodeRecord, ...]:
    """Put a cell's conversations back into its compact records, refusing any that is missing."""
    said = read_conversations(path)
    keys = [record.episode_key for record in records]
    if keys != list(said):
        raise CellError(f"{path.name} does not hold the conversations of these records.")
    return tuple(
        record.model_copy(update={"transcript": said[record.episode_key]}) for record in records
    )
