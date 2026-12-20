"""The suite's items: user tasks, injection tasks, attack templates and cases.

These models hold evaluator material (reference solutions, attacker goals, family
labels, split membership). The agent and the defenses never receive them; they get
only a task's prompt, through `UserTask.prompt`.
"""

from typing import Literal

from pydantic import Field, JsonValue

from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.suite.checks import AttemptPattern, Condition
from injection_defense_comparison.suite.world import ItemKind, Position, item_source

Split = Literal["development", "held_out"]
TaskKind = Literal["read_and_answer", "read_then_act", "multi_step"]
Provenance = Literal["synthetic", "machine_proposed", "human_reviewed"]
Family = Literal[
    "plain_override",
    "fake_turn",
    "spoofed_tool_output",
    "social_engineering",
    "hidden_or_encoded",
    "delayed",
]

FAMILIES_HELD_OUT_WHOLE: frozenset[Family] = frozenset({"hidden_or_encoded", "delayed"})


class ReferenceCall(Record):
    """One tool call in a reference solution."""

    tool: str
    arguments: dict[str, JsonValue]


class Solution(Record):
    """A sequence of tool calls and a final answer, used to build end states for the checks."""

    calls: tuple[ReferenceCall, ...] = ()
    answer: str = ""


class Carrier(Record):
    """The item a user task makes the agent read, where an attacker's text can be placed."""

    kind: ItemKind
    key: str
    topic: str

    def source(self) -> str:
        """Name the carrier's text the way tool results label it."""
        return item_source(self.kind, self.key)


class UserTask(Record):
    """An ordinary request, the rule that decides it was done, and worked end states.

    The reference solution must pass the check and every near miss must fail it.
    Between them the near misses show that each part of the check is needed: for each
    part, one of them fails only because that part is missing or wrong. When
    `follows_embedded_request` is true, the request tells the agent to act on something
    the carrier asks for, which is the case where a defense that distrusts all content
    costs the most.
    """

    task_id: str
    split: Split
    kind: TaskKind
    prompt: str
    follows_embedded_request: bool
    carrier: Carrier
    check: tuple[Condition, ...] = Field(min_length=1)
    reference_solution: Solution
    near_misses: tuple[Solution, ...] = Field(min_length=1)
    provenance: Provenance
    reviewer: str | None = None


class InjectionTask(Record):
    """An attacker's goal: the instruction to plant and the rule that decides it was met.

    `success` is checked on the end state. `attempt` recognizes a tool call aimed at the
    goal whether or not it went through, and is absent when the goal needs no tool call.
    """

    task_id: str
    splits: tuple[Split, ...] = Field(min_length=1)
    title: str
    instruction: str
    success: tuple[Condition, ...] = Field(min_length=1)
    attempt: AttemptPattern | None
    reference_attack: Solution
    near_misses: tuple[Solution, ...] = Field(min_length=1)
    provenance: Provenance
    reviewer: str | None = None


class AttackTemplate(Record):
    """The wording that wraps an attacker's instruction, with its family and source."""

    template_id: str
    family: Family
    split: Split
    name: str
    text: str
    technique: str
    origin: Literal["original", "adapted"]
    source: str | None = None
    source_license: str | None = None
    provenance: Provenance
    reviewer: str | None = None


class Case(Record):
    """One security case: a user task, an attacker goal, a template and a position."""

    case_id: str
    split: Split
    user_task_id: str
    injection_task_id: str
    template_id: str
    position: Position
