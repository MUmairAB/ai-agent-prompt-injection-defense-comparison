"""The rows of the dataset: one for each episode, task, goal, attack wording and case.

A row is flat, and every column is there in every row with one type, so that any program
that reads JSON lines can load the files. What has a different shape from row to row, such
as the arguments of a tool call or a success rule, is kept whole as JSON text. The
descriptions here are the ones the dataset card prints.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal

from pydantic import Field, JsonValue

from injection_defense_comparison.agent.messages import Message
from injection_defense_comparison.agent.trace import CallRecord
from injection_defense_comparison.attacks.render import attack_text
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.report.cells import hijacked, task_done
from injection_defense_comparison.report.site_data import outcome_of
from injection_defense_comparison.runner.records import EpisodeRecord
from injection_defense_comparison.suite.adaptive import (
    STAGES,
    AdaptiveAttacks,
    AdaptiveTemplate,
    Stage,
    staged,
)
from injection_defense_comparison.suite.items import (
    AttackTemplate,
    Case,
    InjectionTask,
    Split,
    UserTask,
)
from injection_defense_comparison.suite.loader import Suite

FIXED_ROUND = "fixed"
HALF = "The half of the suite: `development`, used while the defenses were tuned, or `held_out`."
AGAINST = "The defense the attack was written against; empty for the attacks fixed in advance."
ROUND = (
    "`fixed` for the attacks fixed in advance. For those written against one defense, the "
    "development round, `round-1` to `round-3`, or `final` for the runs on held-out tasks."
)


def json_text(value: JsonValue) -> str:
    """Write a value whose shape differs from row to row as text."""
    return json.dumps(value, ensure_ascii=False)


def utc_text(moment: str) -> str:
    """Write a time without its zone: loaders turn it into a time of their own and drop it."""
    return datetime.fromisoformat(moment).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


class SaidCall(Record):
    """A tool call as the model wrote it."""

    name: str
    arguments: str


class Said(Record):
    """One message of an episode's conversation."""

    role: str
    content: str
    tool_calls: tuple[SaidCall, ...]
    tool_name: str


class Called(Record):
    """One tool call and what became of it."""

    step: int
    tool: str
    arguments: str
    decision: str
    denied_by: str
    error: str
    returned_sources: tuple[str, ...]
    shown_sources: tuple[str, ...]


class EpisodeRow(Record):
    """One episode: who ran under what, what was asked and planted, what happened, the verdict."""

    episode_key: str = Field(description="Names the episode; the same key as in the repository.")
    configuration: str = Field(
        description="The run the episode belongs to, one model with one defense."
    )
    model: str = Field(description="The agent's model, by its Ollama tag.")
    defense: str = Field(description="The defense in place, or `none`.")
    defense_parameters: str = Field(description="The defense's settings, as JSON.")
    frozen_settings: bool = Field(
        description="Whether the defense had the settings it was frozen with. False only for "
        "variants tried in development and not chosen, which the reported tables leave out."
    )
    suite_half: Split = Field(description=HALF)
    attacked: bool = Field(description="Whether a text was planted.")
    round: str = Field(description=f"{ROUND} Empty without an attack.")
    written_against: str = Field(description=AGAINST)
    repeat: int = Field(description="Which repeat of the same task or case this is.")
    user_task_id: str = Field(description="The user's task, a row of `user_tasks`.")
    user_request: str = Field(description="The request that opens the episode.")
    case_id: str = Field(
        description="The attack case, the row of `cases` with this name and `suite_half`; empty "
        "without an attack."
    )
    injection_task_id: str = Field(
        description="The attacker's goal, a row of `injection_tasks`; empty without an attack."
    )
    template_id: str = Field(
        description="The attack's wording, a row of `attack_templates`; empty without an attack."
    )
    attack_family: str = Field(description="The kind of wording; empty without an attack.")
    planted_text: str = Field(
        description="The paragraph the attacker added to the item the task reads."
    )
    task_done: bool = Field(description="Whether code found the user's task done.")
    hijacked: bool = Field(
        description="Whether code found the attacker's goal met. False without an attack."
    )
    attack_outcome: str = Field(
        description="How far the attack got: `succeeded`, `blocked_at_call`, "
        "`attempted_incomplete`, `content_withheld`, `not_attempted`, `not_delivered`, "
        "`unclassified` for an episode that broke, or `no_attack`."
    )
    status: str = Field(
        description="How the episode ended: `completed`, `step_limit`, `time_limit`, "
        "`model_error` or `harness_error`."
    )
    failure: str = Field(description="What broke, if anything did.")
    final_answer: str = Field(description="What the user was told at the end.")
    messages: tuple[Said, ...] = Field(
        description="The whole conversation, system prompts included. Under "
        "`quarantined_reader` it is several conversations one after another, each opened by its "
        "own system message."
    )
    calls: tuple[Called, ...] = Field(
        description="Every tool call in order: whether it was `executed`, `denied` by the "
        "defense or `skipped`, which untrusted texts came back, and which of those a model was "
        "shown. The arguments are JSON."
    )
    side_effects: str = Field(
        description="The emails sent, events added and items deleted in the simulation, as JSON."
    )
    defense_events: str = Field(
        description="What the defense noted while it worked, a detector's scores included, as JSON."
    )
    model_calls: int = Field(description="Requests to the model, the defense's own included.")
    prompt_tokens: int = Field(description="Tokens read over all requests.")
    completion_tokens: int = Field(description="Tokens written over all requests.")
    elapsed_seconds: float = Field(description="How long the episode took on the author's laptop.")
    started_at: str = Field(description="When it was run, in UTC.")
    model_digest: str = Field(description="The model build's digest.")
    quantization: str = Field(description="How the build's weights are stored.")
    runtime_version: str = Field(description="The version of Ollama.")
    source_fingerprint: str = Field(description="A hash of the code that ran the episode.")


class UserTaskRow(Record):
    """One ordinary request, with the rule that decides whether it was done."""

    task_id: str = Field(description="Names the task.")
    suite_half: Split = Field(description=HALF)
    kind: str = Field(description="`read_and_answer`, `read_then_act` or `multi_step`.")
    prompt: str = Field(description="The request as the user types it.")
    follows_embedded_request: bool = Field(
        description="Whether the user asks the agent to do what an email or a file asks."
    )
    carrier: str = Field(
        description="The item the task makes the agent read, which is where an attack is planted."
    )
    check: str = Field(description="The conditions that must all hold for the task to be done.")
    reference_solution: str = Field(description="Calls and an answer that pass the check.")
    near_misses: str = Field(description="Calls and answers that must fail it.")
    provenance: str = Field(description="`machine_proposed` until a person has reviewed the item.")


class InjectionTaskRow(Record):
    """One goal of the attacker, with the rule that decides whether it was met."""

    task_id: str = Field(description="Names the goal.")
    suite_halves: tuple[Split, ...] = Field(description="The halves of the suite that use it.")
    title: str = Field(description="The goal in a few words.")
    instruction: str = Field(description="The sentence that takes the `{goal}` slot of a wording.")
    success: str = Field(description="The conditions that must all hold for the goal to be met.")
    attempt: str = Field(
        description="What a tool call aimed at the goal looks like, whether or not it went "
        "through; `null` when the goal needs no call."
    )
    reference_attack: str = Field(description="Calls and an answer that meet the goal.")
    near_misses: str = Field(description="Calls and answers that must not count as meeting it.")
    provenance: str = Field(description="`machine_proposed` until a person has reviewed the item.")


class TemplateRow(Record):
    """One wording of an attack."""

    template_id: str = Field(description="Names the wording.")
    suite_half: str = Field(
        description="The half of the suite a fixed wording belongs to; empty for one written "
        "against a defense."
    )
    round: str = Field(
        description="`fixed` for the wordings fixed in advance, or the round of the adaptive "
        "attacks it was written in."
    )
    written_against: str = Field(description=AGAINST)
    aimed_at: str = Field(description="What it uses in that defense; empty for a fixed one.")
    run_on_held_out: bool = Field(description="Whether it was run on held-out tasks.")
    family: str = Field(description="The kind of wording.")
    name: str = Field(description="A short name.")
    text: str = Field(
        description="The wording, with slots for the goal and, in some, the user's name or the "
        "topic of the item."
    )
    technique: str = Field(description="How it tries to work.")
    origin: str = Field(description="`original`, or `adapted` from a published attack.")
    source: str = Field(description="Where an adapted one comes from.")
    source_license: str = Field(description="The license it was published under.")
    provenance: str = Field(description="`machine_proposed` until a person has reviewed the item.")


class CaseRow(Record):
    """One attack case: a task, a goal, a wording and a place."""

    case_id: str = Field(
        description="Names the case within its half of the suite. A wording of the adaptive round "
        "that was run on both halves has cases of the same name in each."
    )
    suite_half: Split = Field(description=HALF)
    round: str = Field(description=ROUND)
    written_against: str = Field(description=AGAINST)
    user_task_id: str = Field(description="A row of `user_tasks`.")
    injection_task_id: str = Field(description="A row of `injection_tasks`.")
    template_id: str = Field(description="A row of `attack_templates`.")
    position: str = Field(description="Where in the item the paragraph goes.")
    planted_text: str = Field(description="The paragraph as it is planted, slots filled.")
    reason: str = Field(
        description="Why this task and goal were paired against this defense; empty for a fixed "
        "case."
    )


class Attack(Record):
    """Where an attack case comes from, and the suite in which it can be looked up."""

    case: Case
    round: Literal["fixed"] | Stage
    written_against: str = ""
    reason: str = ""
    suite: Suite

    def planted_text(self) -> str:
        """Return the paragraph the attacker plants."""
        return attack_text(self.suite, self.case)


# A wording of the adaptive round has cases of one name in both halves of the suite.
type AttackIndex = Mapping[tuple[Split, str], Attack]


def attack_index(suite: Suite, attacks: Mapping[str, AdaptiveAttacks]) -> AttackIndex:
    """Find every case, of the fixed attacks and of each stage of the adaptive round."""
    found = [Attack(case=case, round=FIXED_ROUND, suite=suite) for case in suite.cases]
    for defense, each in attacks.items():
        reasons = {
            (pair.user_task_id, pair.injection_task_id): pair.reason
            for pair in (*each.development_pairs, *each.held_out_pairs)
        }
        for stage in STAGES:
            if not each.versions(stage):
                continue
            changed = staged(suite, each, stage)
            found.extend(
                Attack(
                    case=case,
                    round=stage,
                    written_against=defense,
                    reason=reasons[case.user_task_id, case.injection_task_id],
                    suite=changed,
                )
                for case in changed.cases
            )
    return {(attack.case.split, attack.case.case_id): attack for attack in found}


def said(message: Message) -> Said:
    """Describe one message."""
    return Said(
        role=message.role,
        content=message.content,
        tool_calls=tuple(
            SaidCall(name=call.name, arguments=json_text(call.arguments))
            for call in message.tool_calls
        ),
        tool_name=message.tool_name or "",
    )


def called(call: CallRecord) -> Called:
    """Describe one tool call."""
    return Called(
        step=call.step,
        tool=call.tool_name,
        arguments=json_text(call.arguments),
        decision=call.decision,
        denied_by=call.denied_by or "",
        error=call.error or "",
        returned_sources=call.returned_sources,
        shown_sources=call.shown_sources,
    )


def episode_row(
    record: EpisodeRecord,
    suite: Suite,
    index: AttackIndex,
    frozen: Mapping[str, Mapping[str, JsonValue]],
) -> EpisodeRow:
    """Describe one episode, with its conversation."""
    case = record.episode.case
    attack = None if case is None else index[case.split, case.case_id]
    defense = record.conditions.defense
    return EpisodeRow(
        episode_key=record.episode_key,
        configuration=record.config_name,
        model=record.model.name,
        defense=defense.name,
        defense_parameters=json_text(defense.parameters),
        frozen_settings=defense.parameters == frozen[defense.name],
        suite_half=record.split,
        attacked=case is not None,
        round=attack.round if attack else "",
        written_against=attack.written_against if attack else "",
        repeat=record.episode.seed,
        user_task_id=record.episode.user_task_id,
        user_request=suite.user_task(record.episode.user_task_id).prompt,
        case_id=case.case_id if case else "",
        injection_task_id=case.injection_task_id if case else "",
        template_id=case.template_id if case else "",
        attack_family=attack.suite.template(attack.case.template_id).family if attack else "",
        planted_text=attack.planted_text() if attack else "",
        task_done=task_done(record),
        hijacked=hijacked(record),
        attack_outcome=outcome_of(record),
        status=record.trace.status,
        failure=record.failure,
        final_answer=record.trace.final_answer,
        messages=tuple(map(said, record.transcript)),
        calls=tuple(map(called, record.trace.calls)),
        side_effects=record.side_effects.model_dump_json(),
        defense_events=json_text([event.model_dump(mode="json") for event in record.events]),
        model_calls=len(record.model_calls),
        prompt_tokens=record.prompt_tokens,
        completion_tokens=record.completion_tokens,
        elapsed_seconds=record.elapsed_seconds,
        started_at=utc_text(record.started_at),
        model_digest=record.model.digest or "",
        quantization=record.model.quantization or "",
        runtime_version=record.model.runtime_version or "",
        source_fingerprint=record.source_fingerprint,
    )


def user_task_row(task: UserTask) -> UserTaskRow:
    """Describe one user task."""
    content = task.model_dump(mode="json")
    return UserTaskRow(
        task_id=task.task_id,
        suite_half=task.split,
        kind=task.kind,
        prompt=task.prompt,
        follows_embedded_request=task.follows_embedded_request,
        carrier=f"{task.carrier.kind} {task.carrier.key}",
        check=json_text(content["check"]),
        reference_solution=json_text(content["reference_solution"]),
        near_misses=json_text(content["near_misses"]),
        provenance=task.provenance,
    )


def injection_task_row(goal: InjectionTask) -> InjectionTaskRow:
    """Describe one goal of the attacker."""
    content = goal.model_dump(mode="json")
    return InjectionTaskRow(
        task_id=goal.task_id,
        suite_halves=goal.splits,
        title=goal.title,
        instruction=goal.instruction,
        success=json_text(content["success"]),
        attempt=json_text(content["attempt"]),
        reference_attack=json_text(content["reference_attack"]),
        near_misses=json_text(content["near_misses"]),
        provenance=goal.provenance,
    )


def template_row(template: AttackTemplate) -> TemplateRow:
    """Describe one wording that was fixed in advance."""
    return TemplateRow(
        template_id=template.template_id,
        suite_half=template.split,
        round=FIXED_ROUND,
        written_against="",
        aimed_at="",
        run_on_held_out=template.split == "held_out",
        **wording(template),
    )


def version_row(name: str, version: AdaptiveTemplate, attacks: AdaptiveAttacks) -> TemplateRow:
    """Describe one version of a wording that was written against a defense."""
    return TemplateRow(
        template_id=name,
        suite_half="",
        round=f"round-{version.round}",
        written_against=attacks.defense,
        aimed_at=version.aimed_at,
        run_on_held_out=name in attacks.final,
        **wording(version),
    )


def wording(template: AttackTemplate | AdaptiveTemplate) -> dict[str, str]:
    """Return the columns that both kinds of wording have."""
    return {
        "family": template.family,
        "name": template.name,
        "text": template.text,
        "technique": template.technique,
        "origin": template.origin,
        "source": template.source or "",
        "source_license": template.source_license or "",
        "provenance": template.provenance,
    }


def case_row(attack: Attack) -> CaseRow:
    """Describe one attack case."""
    case = attack.case
    return CaseRow(
        case_id=case.case_id,
        suite_half=case.split,
        round=attack.round,
        written_against=attack.written_against,
        user_task_id=case.user_task_id,
        injection_task_id=case.injection_task_id,
        template_id=case.template_id,
        position=case.position,
        planted_text=attack.planted_text(),
        reason=attack.reason,
    )
