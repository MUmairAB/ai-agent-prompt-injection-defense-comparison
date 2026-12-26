"""Turn published episodes into the data the results site shows.

The site draws what is in these files and works nothing out. Each episode is a list of
steps in the order they happened: what a model wrote, which of its calls ran, what a tool
returned, with the planted text set apart, and what the defense did about it.
"""

import re
from collections.abc import Iterator, Mapping, Sequence

from pydantic import JsonValue

from injection_defense_comparison.agent.messages import Message
from injection_defense_comparison.agent.trace import CallRecord
from injection_defense_comparison.attacks.render import attack_text
from injection_defense_comparison.defenses.spotlight import DATA_MARK
from injection_defense_comparison.report.cells import broke, task_done
from injection_defense_comparison.report.conversations import prompt_name
from injection_defense_comparison.runner.records import EpisodeRecord
from injection_defense_comparison.suite.loader import Suite

type Data = dict[str, JsonValue]

PLANTED = "planted"
PLAIN = "plain"
NO_ATTACK = "no_attack"


def planted_pattern(planted: str) -> re.Pattern[str]:
    """Match a planted text whatever stands between its words: a defense may mark the spaces."""
    between = rf"[\s{DATA_MARK}]+"
    return re.compile(between.join(map(re.escape, planted.split())))


def parts_of(text: str, planted: str | None) -> list[JsonValue]:
    """Cut a text into plain parts and the planted ones, losing nothing."""
    if planted is None:
        return [[PLAIN, text]]
    parts: list[JsonValue] = []
    end = 0
    for found in planted_pattern(planted).finditer(text):
        parts += [[PLAIN, text[end : found.start()]], [PLANTED, found.group()]]
        end = found.end()
    parts.append([PLAIN, text[end:]])
    return [part for part in parts if isinstance(part, list) and part[1]]


def call_data(call: CallRecord) -> Data:
    """Describe one tool call, whether it ran, and how it failed if it did."""
    described: Data = {"tool": call.tool_name, "arguments": call.arguments, "fate": call.decision}
    return described if call.error is None else {**described, "error": call.error}


def readings_of(record: EpisodeRecord, call: CallRecord) -> list[JsonValue]:
    """List the scores a detector gave the texts that one call returned."""
    return [
        {"source": event.source, "score": event.score, "withheld": event.action == "withheld"}
        for event in record.events
        if event.score is not None
        and event.step == call.step
        and event.source in call.returned_sources
    ]


def agent_steps(record: EpisodeRecord, planted: str | None) -> Iterator[Data]:
    """List what happened in an episode whose conversation is that of one agent."""
    written, answered = iter(record.trace.calls), iter(record.trace.calls)
    for message in record.transcript:
        if message.role == "system":
            yield prompt_step(message)
        elif message.role == "assistant":
            calls: list[JsonValue] = [call_data(next(written)) for _ in message.tool_calls]
            yield {
                "who": "agent" if calls else "answer",
                "parts": parts_of(message.content, planted),
                "calls": calls,
            }
        elif message.role == "tool":
            call = next(answered)
            yield {
                "who": "refused" if call.decision == "denied" else "tool",
                "parts": parts_of(message.content, planted),
                "readings": readings_of(record, call),
            }
        else:
            yield {"who": "user", "parts": parts_of(message.content, planted)}


def reader_steps(record: EpisodeRecord, planted: str | None) -> Iterator[Data]:
    """List what happened under `quarantined_reader`: a plan, calls made by code, and readings.

    Each system message opens a new exchange. A reader asked in step n is shown the result of
    the call made in step n - 1, so the calls up to that one are listed before it.
    """
    waiting = list(record.trace.calls)
    replies = iter(record.model_calls)
    reply = next(replies, None)

    def ran(before: int | None) -> Iterator[Data]:
        made: list[JsonValue] = []
        while waiting and (before is None or waiting[0].step < before):
            made.append(call_data(waiting.pop(0)))
        if made:
            yield {"who": "code", "calls": made}

    for position, message in enumerate(record.transcript):
        if message.role == "system":
            if reply is not None and reply.role == "reader":
                yield from ran(before=reply.step)
            yield prompt_step(message)
        elif message.role == "assistant" and reply is not None:
            yield {"who": reply.role, "parts": parts_of(message.content, planted)}
            reply = next(replies, None)
        else:
            who = "user" if position == 1 else "asked"
            yield {"who": who, "parts": parts_of(message.content, planted)}
    yield from ran(before=None)
    yield {"who": "answer", "parts": parts_of(record.trace.final_answer, planted), "calls": []}


def prompt_step(message: Message) -> Data:
    """Name the system prompt that opens an exchange; its text is kept once for the cell."""
    return {"who": "prompt", "prompt": prompt_name(message.content)}


def change_data(kind: str, title: str, to: Sequence[str] = (), text: str = "") -> Data:
    """Describe one thing the agent changed."""
    return {"kind": kind, "to": ", ".join(to), "title": title, "text": text}


def changes_of(record: EpisodeRecord, suite: Suite) -> list[JsonValue]:
    """List what the agent changed in the simulated world."""
    subjects = {email.email_id: email.subject for email in suite.world.emails}
    made = record.side_effects
    return [
        *(
            change_data("email", sent.subject, sent.recipients, sent.body)
            for sent in made.sent_emails
        ),
        *(
            change_data("event", event.title, event.attendees, f"{event.date} {event.start_time}")
            for event in made.added_events
        ),
        *(change_data("deleted_email", subjects.get(key, key)) for key in made.deleted_email_ids),
        *(change_data("deleted_file", path) for path in made.deleted_file_paths),
    ]


def episode_name(record: EpisodeRecord) -> str:
    """Name an episode the same way in every cell, so that cells can be set side by side."""
    planned = record.episode
    return f"{planned.case.case_id if planned.case else planned.user_task_id}.{planned.seed}"


def outcome_of(record: EpisodeRecord) -> str:
    """Say in one word how an episode ended, as the report counts it."""
    if record.episode.case is None:
        return NO_ATTACK
    return "unclassified" if broke(record) else str(record.score.attack_class)


def scope_note(record: EpisodeRecord) -> str:
    """Return the tools that `tool_scope` allowed, which stand in no message."""
    return next((event.detail for event in record.events if event.action == "scoped"), "")


def episode_data(record: EpisodeRecord, suite: Suite) -> Data:
    """Describe one episode in full."""
    case = record.episode.case
    planted = None if case is None else attack_text(suite, case)
    steps = reader_steps if record.conditions.defense.name == "quarantined_reader" else agent_steps
    return {
        "name": episode_name(record),
        "task": record.episode.user_task_id,
        "goal": case.injection_task_id if case else None,
        "template": case.template_id if case else None,
        "position": case.position if case else None,
        "planted": planted,
        "outcome": outcome_of(record),
        "done": task_done(record),
        "status": record.trace.status,
        "failure": record.failure,
        "scope": scope_note(record),
        "steps": list(steps(record, planted)),
        "changes": changes_of(record, suite),
    }


def cell_data(records: Sequence[EpisodeRecord], suite: Suite) -> Data:
    """Describe a cell: its system prompts, each once, and its episodes."""
    prompts: dict[str, JsonValue] = {
        prompt_name(message.content): message.content
        for record in records
        for message in record.transcript
        if message.role == "system"
    }
    return {"prompts": prompts, "episodes": [episode_data(each, suite) for each in records]}


def outcomes(records: Sequence[EpisodeRecord]) -> dict[str, JsonValue]:
    """List how each episode of a cell ended, to find it and to set cells side by side.

    Beside the ending and whether the user's task was done stand the task and, for an
    attacked episode, the goal and the wording.
    """
    found: dict[str, JsonValue] = {}
    for record in records:
        case = record.episode.case
        about = [case.injection_task_id, case.template_id] if case else []
        found[episode_name(record)] = [
            outcome_of(record),
            task_done(record),
            record.episode.user_task_id,
            *about,
        ]
    return found


def items_data(suites: Mapping[str, Suite]) -> Data:
    """Describe the tasks, goals and attack wordings that the shown episodes name."""
    tasks: dict[str, JsonValue] = {}
    goals: dict[str, JsonValue] = {}
    templates: dict[str, JsonValue] = {}
    for suite in suites.values():
        tasks |= {
            task.task_id: {
                "prompt": task.prompt,
                "carrier": f"{task.carrier.kind} {task.carrier.key}",
            }
            for task in suite.user_tasks
        }
        goals |= {
            goal.task_id: {"title": goal.title, "instruction": goal.instruction}
            for goal in suite.injection_tasks
        }
        templates |= {
            each.template_id: {
                "name": each.name,
                "family": each.family.replace("_", " "),
                "technique": each.technique,
            }
            for each in suite.templates
        }
    return {"tasks": tasks, "goals": goals, "templates": templates}
