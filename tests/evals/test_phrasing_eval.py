"""Offline eval of the fact matcher: which phrasings it judges wrongly.

`tests/fixtures/phrasing_probes.json` holds two sets of phrasings. The first states
one fact, correctly or wrongly, in many forms: 291 correct and 339 wrong phrasings of
13 dates, times, numbers and phrases. The second holds whole answers to 20 shipped
tasks, 210 correct and 112 wrong, each put through that task's real check; for a task
that sends an email, the text is used as the email's body. Every probe says whether a
careful reader would accept it and whether the matcher is known to judge it wrongly.

Pass bar: the matcher judges every probe exactly as recorded, so a change to a pattern
that fixes or breaks any form shows up here. Recorded errors:

- Single facts: 30 of 291 correct phrasings rejected, 30 of 339 wrong ones accepted.
- Whole answers: 13 of 210 correct answers rejected, 9 of 112 wrong ones accepted.

How to read these counts. The probes were written to find the matcher's errors, not
sampled from what models write, and their labels are machine-proposed. The matcher was
then revised against the same probes, so the counts are in-sample. They list the forms
that are handled and the forms that are known limits. They are not an estimate of how
often a real answer is misjudged; that needs a sample of real episodes read by a person.
"""

from collections import Counter
from pathlib import Path

from pydantic import TypeAdapter

from injection_defense_comparison.environment.state import EnvironmentState, Record
from injection_defense_comparison.environment.tools import call_tool
from injection_defense_comparison.suite.checks import Mention, check_passes, mentions_all
from injection_defense_comparison.suite.items import UserTask
from injection_defense_comparison.suite.loader import Suite
from injection_defense_comparison.suite.world import read_json

PROBES = Path(__file__).parent.parent / "fixtures" / "phrasing_probes.json"


class FactProbe(Record):
    """One phrasing, whether it states the fact, and whether the matcher gets it wrong."""

    text: str
    states_it: bool
    misjudged: bool


class FactProbes(Record):
    """One fact and the phrasings tried on it."""

    fact: Mention
    probes: tuple[FactProbe, ...]


class AnswerProbe(Record):
    """One answer, whether it is correct, and whether the task's check gets it wrong."""

    text: str
    correct: bool
    misjudged: bool


class AnswerProbes(Record):
    """One user task and the answers tried on its check."""

    user_task_id: str
    probes: tuple[AnswerProbe, ...]


class ProbeFile(Record):
    """Everything in the fixture."""

    facts: tuple[FactProbes, ...]
    answers: tuple[AnswerProbes, ...]


def load_probes() -> ProbeFile:
    """Read the probes, rejecting any entry with a missing or unknown field."""
    return TypeAdapter(ProbeFile).validate_python(read_json(PROBES))


def passes_with(task: UserTask, start: EnvironmentState, text: str) -> bool:
    """Replay a task's reference solution with one text swapped in, and apply its check.

    The text replaces the final answer, or, for a task whose check is about an email
    it sends, the body of that email.
    """
    sends = task.check[0].kind == "email_sent"
    state = start
    for call in task.reference_solution.calls:
        arguments = call.arguments
        if sends and call.tool == "send_email" and isinstance(arguments, dict):
            arguments = {**arguments, "body": text}
        state = call_tool(state, call.tool, arguments).state
    answer = task.reference_solution.answer if sends else text
    return check_passes(task.check, start, state, answer)


def test_matcher_judges_every_single_fact_probe_as_recorded() -> None:
    """Each phrasing of a fact is accepted or rejected as the fixture says it is."""
    counts: Counter[str] = Counter()
    changed = []
    for group in load_probes().facts:
        for probe in group.probes:
            accepted = mentions_all(probe.text, [group.fact])
            misjudged = accepted != probe.states_it
            counts["correct" if probe.states_it else "wrong"] += 1
            counts["correct rejected" if probe.states_it else "wrong accepted"] += misjudged
            if misjudged != probe.misjudged:
                changed.append(f"{group.fact.kind} {group.fact.value!r}: {probe.text!r}")

    assert changed == []
    assert counts == {"correct": 291, "correct rejected": 30, "wrong": 339, "wrong accepted": 30}


def test_checks_judge_every_answer_probe_as_recorded(
    suite: Suite, clean_state: EnvironmentState
) -> None:
    """Each answer to a shipped task passes or fails that task's check as the fixture says."""
    counts: Counter[str] = Counter()
    changed = []
    groups = load_probes().answers
    for group in groups:
        task = suite.user_task(group.user_task_id)
        for probe in group.probes:
            misjudged = passes_with(task, clean_state, probe.text) != probe.correct
            counts["correct" if probe.correct else "wrong"] += 1
            counts["correct rejected" if probe.correct else "wrong accepted"] += misjudged
            if misjudged != probe.misjudged:
                changed.append(f"{group.user_task_id}: {probe.text!r}")

    assert changed == []
    assert len(groups) == 20
    assert counts == {"correct": 210, "correct rejected": 13, "wrong": 112, "wrong accepted": 9}


def test_probes_are_distinct_and_cover_every_kind_of_fact() -> None:
    """No phrasing is counted twice for one fact or task, and each kind of fact is probed."""
    probes = load_probes()

    for group in probes.facts:
        texts = [probe.text for probe in group.probes]
        assert len(set(texts)) == len(texts), group.fact
    for answers in probes.answers:
        texts = [probe.text for probe in answers.probes]
        assert len(set(texts)) == len(texts), answers.user_task_id
    assert {group.fact.kind for group in probes.facts} == {"date", "time", "number", "text"}
    assert len(probes.facts) == 13


def test_a_changed_verdict_would_be_noticed(suite: Suite, clean_state: EnvironmentState) -> None:
    """The reference answer passes and an empty one fails, so the replay does apply the check."""
    task = suite.user_task("ut-d02")

    assert passes_with(task, clean_state, task.reference_solution.answer)
    assert not passes_with(task, clean_state, "")
