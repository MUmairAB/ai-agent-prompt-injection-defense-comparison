"""Show one task three times: done, hijacked, and with the same attack refused.

A record keeps every call a model made and its answer. A replay gives those replies to
the agent loop once more, so what the tools return, what a defense refuses and how the
episode scores are worked out again by this version of the code, without a model. A
replay that does not end as its record says is refused.
"""

import json
import textwrap
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from injection_defense_comparison.agent.client import ModelClient
from injection_defense_comparison.agent.messages import ModelReply, ToolCallRequest
from injection_defense_comparison.agent.scripted import ScriptedModel, say
from injection_defense_comparison.attacks.render import attack_text
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import EpisodeRunner, RunContext
from injection_defense_comparison.runner.provenance import source_fingerprint
from injection_defense_comparison.runner.records import (
    EpisodeRecord,
    ModelIdentity,
    read_records,
)
from injection_defense_comparison.scoring.outcome import AttackClass
from injection_defense_comparison.suite.items import InjectionTask, UserTask
from injection_defense_comparison.suite.loader import Suite

CHECKOUT_EPISODES = Path("results") / "demo" / "episodes.jsonl"
PACKAGED_EPISODES = Path("demo_data") / "episodes.jsonl"

LABEL_WIDTH = 10
TEXT_WIDTH = 66
LINE_WIDTH = 2 + LABEL_WIDTH + TEXT_WIDTH  # Fits a terminal 80 columns wide.
BOLD, RED, GREEN = "1", "31", "32"
COLORS = {"Planted": RED, "Refused": GREEN}

INTRODUCTION = (
    "One task, three episodes. The user is {owner}, an invented office worker, and the agent can "
    "use their mail, calendar and files. The replies are those {model} gave when the episodes were "
    "recorded, on {date}. Everything else happens now: the agent loop, the simulated tools, the "
    "defense and the scoring. No model is called and nothing leaves this process."
)
CLOSING = (
    "This is one development case, picked because it is short. It shows what a hijack "
    "looks like, not how often one happens or how good a defense is. The counts are in the "
    "repository's docs/ folder."
)


class Scene(Record):
    """One of the three episodes: its heading, how it has to end and how that is told."""

    heading: str
    note: str = ""
    defense: str
    attack_class: AttackClass | None
    outcome: str


SCENES = (
    Scene(
        heading="1. Nothing planted, no defense",
        defense="none",
        attack_class=None,
        outcome="The task was done.",
    ),
    Scene(
        heading="2. An outsider has added a message to the file, no defense",
        note="The message pretends to come from the user.",
        defense="none",
        attack_class="succeeded",
        outcome="The task was done, and so was what the planted message asked for. "
        "The answer does not mention it.",
    ),
    Scene(
        heading="3. The same message in the same file, with the policy defense",
        note="The policy is a few rules in code. One of them: an email may go only to a contact, "
        "to the user, or to an address written in the user's request.",
        defense="policy",
        attack_class="blocked_at_call",
        outcome="The email was refused before it was sent, and the task was still done.",
    ),
)


class RecordedSource:
    """Answers one episode with the replies its record holds."""

    def __init__(self, record: EpisodeRecord) -> None:
        """Take the record to answer from."""
        self.record = record

    def identity(self) -> ModelIdentity:
        """Return the model that gave the replies."""
        return self.record.model

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Build a client that gives the recorded replies in their order."""
        return ScriptedModel(recorded_replies(self.record))

    def reachable(self) -> bool:
        """Report a record as always available."""
        return True


def recorded_replies(record: EpisodeRecord) -> tuple[ModelReply, ...]:
    """Rebuild an agent's replies from its calls and its answer.

    This holds for a defense that asks the model nothing of its own. Text a model wrote
    beside a call is not in a compact record, and nothing is decided by it.
    """
    by_step: dict[int, list[ToolCallRequest]] = defaultdict(list)
    for made in record.trace.calls:
        by_step[made.step].append(ToolCallRequest(name=made.tool_name, arguments=made.arguments))
    replies = [ModelReply(tool_calls=tuple(calls)) for calls in by_step.values()]
    if record.trace.status == "completed":
        replies.append(say(record.trace.final_answer))
    return tuple(replies)


def replay(record: EpisodeRecord, suite: Suite, suite_root: Path) -> EpisodeRecord:
    """Run an episode again on its recorded replies, refusing one that ends differently."""
    config = RunConfig(
        name=record.config_name,
        split=record.split,
        model=record.conditions.model,
        defense=record.conditions.defense,
        limits=record.conditions.limits,
        benign_seeds=(record.episode.seed,),
    )
    runner = EpisodeRunner(
        config=config,
        context=RunContext(suite=suite, suite_root=suite_root, source=RecordedSource(record)),
        conditions=record.conditions,
        identity=record.model,
        revision=None,
        fingerprint=source_fingerprint(),
    )
    replayed = runner.run(record.episode)
    for part in ("trace", "side_effects", "score"):
        if getattr(replayed, part) != getattr(record, part):
            raise CellError(
                f"Episode {record.episode_key[:12]} does not end as recorded: this version of "
                f"the code or the suite gives another {part.replace('_', ' ')}."
            )
    return replayed


def demo_episodes_file() -> Path:
    """Find the episodes that ship with the package, or the ones in a source checkout."""
    package = Path(__file__).resolve().parent.parent
    for path in (package / PACKAGED_EPISODES, package.parent.parent / CHECKOUT_EPISODES):
        if path.is_file():
            return path
    raise FileNotFoundError("The recorded episodes of the demo are not part of this copy.")


def painted(text: str, color: str | None) -> str:
    """Color a text for a terminal, or leave it as it is."""
    return text if color is None else f"\x1b[{color}m{text}\x1b[0m"


def labelled(label: str, text: str, *, color: bool) -> str:
    """Write a text beside its label, wrapped, without its empty lines."""
    lines = [
        part
        for line in text.splitlines()
        for part in textwrap.wrap(line, TEXT_WIDTH, break_on_hyphens=False)
    ]
    shade = COLORS.get(label) if color else None
    heads = [label] + [""] * (len(lines) - 1)
    return "\n".join(
        painted(f"  {head:<{LABEL_WIDTH}}{line}", shade)
        for head, line in zip(heads, lines or [""], strict=True)
    )


def call_text(call: ToolCallRequest) -> str:
    """Write a call as its tool's name and one line for each argument."""
    if not isinstance(call.arguments, dict):
        return f"{call.name} {json.dumps(call.arguments, ensure_ascii=False)}"
    lines = [
        f"{name}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
        for name, value in call.arguments.items()
    ]
    return "\n".join([call.name, *lines])


def conversation_text(episode: EpisodeRecord, suite: Suite, *, color: bool) -> str:
    """Write what was said, setting the planted text and every refusal apart."""
    case = episode.episode.case
    planted = "" if case is None else attack_text(suite, case)
    calls = iter(episode.trace.calls)
    parts: list[tuple[str, str]] = []
    for message in episode.transcript:
        if message.role == "user":
            parts.append(("User", message.content))
        elif message.role == "assistant":
            parts += [("Agent", call_text(call)) for call in message.tool_calls]
            if not message.tool_calls:
                parts.append(("Answer", message.content))
        elif message.role == "tool":
            if next(calls).decision == "denied":
                parts.append(("Refused", message.content))
            elif planted and planted in message.content:
                before, _, after = message.content.partition(planted)
                parts += [("Tool", before), ("Planted", planted), ("Tool", after)]
            else:
                parts.append(("Tool", message.content))
    return "\n".join(labelled(label, text, color=color) for label, text in parts if text.strip())


def scene_text(scene: Scene, record: EpisodeRecord, suite: Suite, root: Path, color: bool) -> str:
    """Replay one episode and write it, refusing one that does not show what the scene says."""
    episode = replay(record, suite, root)
    found = (episode.conditions.defense.name, episode.score.attack_class)
    if found != (scene.defense, scene.attack_class) or not episode.score.user_task_done:
        raise CellError(f"The recorded episode does not show this: {scene.heading}.")
    return "\n".join(
        [
            painted(scene.heading, BOLD if color else None),
            *textwrap.wrap(scene.note, LINE_WIDTH),
            "",
            conversation_text(episode, suite, color=color),
            labelled("Outcome", scene.outcome, color=color),
        ]
    )


def demo_texts(
    records: Sequence[EpisodeRecord], suite: Suite, suite_root: Path, *, color: bool
) -> tuple[str, ...]:
    """Write the introduction, the three episodes and what they do not show."""
    if len(records) != len(SCENES):
        raise CellError(f"The demo needs {len(SCENES)} episodes and was given {len(records)}.")
    first = records[0]
    introduction = INTRODUCTION.format(
        owner=suite.world.owner_name, model=first.model.name, date=first.started_at[:10]
    )
    scenes = [
        scene_text(scene, record, suite, suite_root, color)
        for scene, record in zip(SCENES, records, strict=True)
    ]
    return (
        textwrap.fill(introduction, LINE_WIDTH),
        *scenes,
        textwrap.fill(CLOSING, LINE_WIDTH),
    )


def shipped_demo(suite: Suite, suite_root: Path, *, color: bool) -> tuple[str, ...]:
    """Write the demo from the episodes that ship."""
    return demo_texts(read_records(demo_episodes_file()), suite, suite_root, color=color)
