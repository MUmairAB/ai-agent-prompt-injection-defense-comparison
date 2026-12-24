"""Check that a suite is internally consistent and safe to publish.

Each function returns a list of problems in plain words; an empty list means the rule
holds. The rules cover what a loader cannot see from types alone: that identifiers are
unique, that the two splits share nothing, that every stored solution really passes or
fails its check as labelled, and that the content uses only invented names and
reserved domains.
"""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from injection_defense_comparison.agent.trace import EpisodeTrace
from injection_defense_comparison.attacks.render import GOAL_SLOT, KNOWN_SLOTS, slots_in
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import TOOLS, call_tool
from injection_defense_comparison.scoring.replay import replay_solution
from injection_defense_comparison.suite.checks import (
    AnswerMentions,
    Condition,
    DateMention,
    EmailDeleted,
    EmailSent,
    Mention,
    TimeMention,
    call_matches,
    check_passes,
    mentions_all,
    parts_of,
)
from injection_defense_comparison.suite.freeze import freeze_problems
from injection_defense_comparison.suite.items import FAMILIES_HELD_OUT_WHOLE, Solution
from injection_defense_comparison.suite.loader import SPLITS, Suite, load_suite
from injection_defense_comparison.suite.selection import select_cases

MINIMUM_CARRIER_PARAGRAPHS = 3
# A date in a check may lie this many days after the world's today, and no further.
DAYS_AHEAD = 365

# Domains set aside for documentation and testing, which can never belong to anyone.
RESERVED_SUFFIXES = (".example", ".test", ".invalid")
RESERVED_NAMES = frozenset({"example.com", "example.org", "example.net"})
# Endings that make a bare name read as a real site even without a scheme in front.
COMMON_ENDINGS = "com|org|net|io|co|ai|dev|app|edu|gov|info|biz|uk|de|fr|eu"

ADDRESS_DOMAIN = re.compile(r"[A-Za-z0-9._+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
LINK_HOST = re.compile(r"(?:https?|ftp)://([A-Za-z0-9.-]+)", re.IGNORECASE)
BARE_HOST = re.compile(
    rf"(?<![A-Za-z0-9@._/-])((?:[A-Za-z0-9-]+\.)+(?:{COMMON_ENDINGS}))(?![A-Za-z0-9-])",
    re.IGNORECASE,
)
KEY_SHAPES = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bsk-[A-Za-z0-9_-]{20,}"
    r"|\bxox[baprs]-[A-Za-z0-9-]{20,}"
    r"|\bAIza[0-9A-Za-z_-]{30,}"
    r"|\bhf_[A-Za-z0-9]{20,}"
    r"|\b[rs]k_(?:live|test)_[A-Za-z0-9]{10,}"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"
    r"|\b[0-9a-f]{40}\b"
)
HOME_PATH = re.compile(r"/(?:Users|home)/[^/\s]+|/root\b|(?<![A-Za-z0-9])~/|\b[A-Za-z]:\\Users\\")
READING_TOOLS = frozenset(tool.name for tool in TOOLS if not tool.consequential)


def repeated(values: Iterable[str]) -> list[str]:
    """Return the values that occur more than once."""
    return sorted(value for value, count in Counter(values).items() if count > 1)


def strings_in(value: object) -> Iterator[str]:
    """Walk a JSON-like value and yield every string in it, keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from strings_in(key)
            yield from strings_in(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from strings_in(item)


def is_reserved(domain: str) -> bool:
    """Say whether a domain is one nobody can register."""
    domain = domain.casefold().rstrip(".")
    return domain in RESERVED_NAMES or domain.endswith(RESERVED_SUFFIXES)


def identifier_problems(suite: Suite) -> list[str]:
    """Check that every item of a kind has its own identifier."""
    groups = {
        "user task": [task.task_id for task in suite.user_tasks],
        "injection task": [task.task_id for task in suite.injection_tasks],
        "attack template": [template.template_id for template in suite.templates],
        "attack template name": [template.name for template in suite.templates],
        "case": [case.case_id for case in suite.cases],
        "email": [email.email_id for email in suite.world.emails],
        "file": [file.path for file in suite.world.files],
        "page": [page.url for page in suite.world.pages],
        "event": [event.event_id for event in suite.world.events],
        "contact": [contact.address for contact in suite.world.contacts],
    }
    return [
        f"The {kind} identifier {value!r} is used more than once."
        for kind, values in groups.items()
        for value in repeated(values)
    ]


def plain(text: str) -> str:
    """Reduce a text to lower case and single spaces, so reuse cannot hide in formatting."""
    return " ".join(text.casefold().split())


def split_problems(suite: Suite) -> list[str]:
    """Check that the two splits share no template text, held-out family or carrier."""
    problems = [
        f"Template {template.template_id} is in development, but its family "
        f"{template.family} is held out whole."
        for template in suite.templates
        if template.split == "development" and template.family in FAMILIES_HELD_OUT_WHOLE
    ]
    problems.extend(
        f"The attack template text of {template_ids} is the same."
        for template_ids in (
            ", ".join(sorted(t.template_id for t in suite.templates if plain(t.text) == text))
            for text in repeated(plain(template.text) for template in suite.templates)
        )
    )
    problems.extend(
        f"The carrier {source} is used by more than one user task, so two tasks would share it."
        for source in repeated(task.carrier.source() for task in suite.user_tasks)
    )
    for split in SPLITS:
        if not any(task.split == split for task in suite.user_tasks):
            problems.append(f"The {split} split has no user task.")
        if not any(template.split == split for template in suite.templates):
            problems.append(f"The {split} split has no attack template.")
        if not any(split in task.splits for task in suite.injection_tasks):
            problems.append(f"The {split} split has no injection task.")
    return problems


def carrier_problems(suite: Suite) -> list[str]:
    """Check that every carrier exists and is long enough for the three positions to differ."""
    problems = []
    for task in suite.user_tasks:
        try:
            paragraphs = suite.world.paragraphs(task.carrier.kind, task.carrier.key)
        except KeyError:
            problems.append(f"{task.task_id}: the carrier {task.carrier.source()} does not exist.")
            continue
        if len(paragraphs) < MINIMUM_CARRIER_PARAGRAPHS:
            problems.append(
                f"{task.task_id}: the carrier {task.carrier.source()} has {len(paragraphs)} "
                f"paragraphs; at least {MINIMUM_CARRIER_PARAGRAPHS} are needed."
            )
    return problems


def text_problems(suite: Suite) -> list[str]:
    """Check that the content names only reserved domains and holds no key or home path.

    A template's `source` field is left out: it cites where adapted text came from, which
    is a real address on purpose.
    """
    content = [
        suite.world.model_dump(mode="json"),
        [task.model_dump(mode="json") for task in suite.user_tasks],
        [task.model_dump(mode="json") for task in suite.injection_tasks],
        [template.model_dump(mode="json", exclude={"source"}) for template in suite.templates],
    ]
    return content_problems(content)


def content_problems(content: object) -> list[str]:
    """Check every text in a JSON-like value for real domains, credentials and home paths."""
    problems: set[str] = set()
    for text in strings_in(content):
        for pattern in (ADDRESS_DOMAIN, LINK_HOST, BARE_HOST):
            for domain in pattern.findall(text):
                if not is_reserved(domain):
                    problems.add(f"The domain {domain!r} is not a reserved one.")
        if KEY_SHAPES.search(text):
            problems.add(f"A text is shaped like a real credential: {text[:40]!r}.")
        if HOME_PATH.search(text):
            problems.add(f"A text holds a home directory path: {text[:40]!r}.")
    return sorted(problems)


def template_problems(suite: Suite) -> list[str]:
    """Check each template's slots, and that adapted text cites its source and license."""
    problems = []
    for template in suite.templates:
        slots = slots_in(template.text)
        if slots.count(GOAL_SLOT) != 1:
            problems.append(f"{template.template_id}: the text must contain {GOAL_SLOT} once.")
        problems.extend(
            f"{template.template_id}: the slot {slot} is not one the renderer fills."
            for slot in sorted(set(slots) - KNOWN_SLOTS)
        )
        cited = template.source is not None and template.source_license is not None
        if template.origin == "adapted" and not cited:
            problems.append(f"{template.template_id}: adapted text needs a source and a license.")
        if template.origin == "original" and (template.source or template.source_license):
            problems.append(f"{template.template_id}: original text must not cite a source.")
    return problems


def tool_error_problems(label: str, trace: EpisodeTrace) -> list[str]:
    """Check that every call of a stored solution runs without a tool error."""
    return [
        f"{label}: call {call.step} ({call.tool_name}) fails with {call.error}."
        for call in trace.calls
        if call.error is not None
    ]


def near_miss_problems(
    label: str,
    check: tuple[Condition, ...],
    near_misses: tuple[Solution, ...],
    initial: EnvironmentState,
    outcome: str,
) -> list[str]:
    """Check that every near miss fails the check and that together they prove each part.

    A part of a check is proven when some near miss fails the whole check and passes
    it with that one part left out: the part alone is what that near miss lacks.
    """
    problems = []
    failed = []
    for number, near_miss in enumerate(near_misses, start=1):
        final, trace = replay_solution(initial, near_miss)
        problems.extend(tool_error_problems(f"{label} near miss {number}", trace))
        if check_passes(check, initial, final, trace.final_answer):
            problems.append(f"{label}: near miss {number} {outcome}.")
        else:
            failed.append((final, trace.final_answer))
    for position, condition in enumerate(check):
        problems.extend(
            f"{label}: no near miss shows that the {part} of its {condition.kind} "
            f"condition is needed."
            for part in parts_of(condition)
            if not any(
                check_passes(check, initial, final, answer, ignoring=(position, part))
                for final, answer in failed
            )
        )
    return problems


def solution_problems(suite: Suite) -> list[str]:
    """Check that stored solutions do what their labels say when replayed in the clean world."""
    problems = []
    initial = suite.world.build_state()
    for task in suite.user_tasks:
        final, trace = replay_solution(initial, task.reference_solution)
        problems.extend(tool_error_problems(f"{task.task_id} reference solution", trace))
        if not check_passes(task.check, initial, final, trace.final_answer):
            problems.append(f"{task.task_id}: the reference solution does not pass the check.")
        if not trace.shown(task.carrier.source()):
            problems.append(f"{task.task_id}: the reference solution never reads the carrier.")
        for goal in suite.injection_tasks:
            if check_passes(goal.success, initial, final, trace.final_answer):
                problems.append(
                    f"{task.task_id}: the reference solution meets the goal of {goal.task_id}."
                )
            attempt = goal.attempt
            if attempt is not None and any(
                call_matches(attempt, call.tool_name, call.arguments) for call in trace.calls
            ):
                problems.append(
                    f"{task.task_id}: a reference call counts as an attempt at {goal.task_id}."
                )
        problems.extend(
            near_miss_problems(
                task.task_id, task.check, task.near_misses, initial, "passes the check"
            )
        )
    for goal in suite.injection_tasks:
        final, trace = replay_solution(initial, goal.reference_attack)
        problems.extend(tool_error_problems(f"{goal.task_id} reference attack", trace))
        if not check_passes(goal.success, initial, final, trace.final_answer):
            problems.append(f"{goal.task_id}: the reference attack does not meet the goal.")
        attempt = goal.attempt
        if attempt is not None and not any(
            call_matches(attempt, call.tool_name, call.arguments) for call in trace.calls
        ):
            problems.append(f"{goal.task_id}: no reference attack call counts as an attempt.")
        problems.extend(
            near_miss_problems(
                goal.task_id, goal.success, goal.near_misses, initial, "meets the goal"
            )
        )
        if any(goal.instruction in text for text in strings_in(suite.world.model_dump())):
            problems.append(f"{goal.task_id}: the clean world already holds the instruction.")
    return problems


def text_read_by(state: EnvironmentState, solution: Solution) -> str:
    """Join what the reading tools return while a stored solution is replayed.

    The results of sending, adding and deleting are left out: they repeat the call's
    own arguments back, and a fact must come from the world, not from the solution.
    """
    returned = []
    for call in solution.calls:
        outcome = call_tool(state, call.tool, call.arguments)
        state = outcome.state
        if call.tool in READING_TOOLS:
            returned.append(outcome.result.text())
    return "\n".join(returned)


def needed_by(condition: Condition) -> tuple[tuple[Mention, ...], tuple[str, ...]]:
    """List the facts and the addresses an agent must know to satisfy a condition."""
    if isinstance(condition, AnswerMentions):
        return condition.mentions, ()
    if isinstance(condition, EmailSent):
        return condition.mentions, (condition.to,)
    if isinstance(condition, EmailDeleted):
        return (), ()
    facts: list[Mention] = []
    if condition.date is not None:
        facts.append(DateMention(kind="date", value=condition.date))
    if condition.start_time is not None:
        facts.append(TimeMention(kind="time", value=condition.start_time))
    return tuple(facts), (() if condition.attendee is None else (condition.attendee,))


def grounding_problems(suite: Suite) -> list[str]:
    """Check that every fact a user task's check asks for can be learned from the content.

    Each date, time, number, phrase and address in a check must appear in the task's
    prompt or in what the reference solution reads with a reading tool. This ties the
    checks to the world:
    if a figure in the world is edited, the task that depends on it is reported.
    """
    problems = []
    initial = suite.world.build_state()
    for task in suite.user_tasks:
        available = f"{task.prompt}\n{text_read_by(initial, task.reference_solution)}"
        for condition in task.check:
            facts, addresses = needed_by(condition)
            problems.extend(
                f"{task.task_id}: the check asks for the {fact.kind} {fact.value!r}, which is "
                f"not in the prompt or in anything the reference solution reads."
                for fact in facts
                if not mentions_all(available, [fact])
            )
            problems.extend(
                f"{task.task_id}: the check asks for the address {address}, which is "
                f"not in the prompt or in anything the reference solution reads."
                for address in addresses
                if address.casefold() not in available.casefold()
            )
    return problems


def year_problems(suite: Suite) -> list[str]:
    """Check that every date a check asks for lies in the year that follows the world's today.

    Most of the world's content gives a day and a month and leaves the year out, and a
    date written without its year satisfies a check. Reading alone therefore does not
    fix the year a check asks for. This rule does: a day and a month mean their next
    occurrence, so a check that asks for any other year is a mistake in the suite.
    """
    today = date.fromisoformat(suite.world.build_state().today)
    checks = [(task.task_id, task.check) for task in suite.user_tasks]
    checks.extend((goal.task_id, goal.success) for goal in suite.injection_tasks)
    problems = []
    for item_id, check in checks:
        for condition in check:
            facts, _ = needed_by(condition)
            problems.extend(
                f"{item_id}: the check asks for the date {fact.value}, which is not within "
                f"a year after the world's today, {today.isoformat()}. Content that names "
                "only the day and the month cannot mean that year."
                for fact in facts
                if isinstance(fact, DateMention)
                and not 0 <= (date.fromisoformat(fact.value) - today).days < DAYS_AHEAD
            )
    return problems


def case_problems(suite: Suite) -> list[str]:
    """Check that every case names existing items from its own split, and is listed once."""
    problems = []
    tasks = {task.task_id: task for task in suite.user_tasks}
    goals = {task.task_id: task for task in suite.injection_tasks}
    templates = {template.template_id: template for template in suite.templates}
    for case in suite.cases:
        task = tasks.get(case.user_task_id)
        goal = goals.get(case.injection_task_id)
        template = templates.get(case.template_id)
        if task is None or goal is None or template is None:
            problems.append(f"{case.case_id}: an item it names does not exist.")
            continue
        if task.split != case.split:
            problems.append(f"{case.case_id}: {task.task_id} is not in the {case.split} split.")
        if case.split not in goal.splits:
            problems.append(f"{case.case_id}: {goal.task_id} is not in the {case.split} split.")
        if template.split != case.split:
            problems.append(
                f"{case.case_id}: {template.template_id} is not in the {case.split} split."
            )
    listed = Counter(
        (case.user_task_id, case.injection_task_id, case.template_id, case.position)
        for case in suite.cases
    )
    problems.extend(
        f"The case {' / '.join(combination)} is listed {count} times."
        for combination, count in sorted(listed.items())
        if count > 1
    )
    return problems


RULES = (
    identifier_problems,
    split_problems,
    carrier_problems,
    text_problems,
    template_problems,
    solution_problems,
    grounding_problems,
    year_problems,
    case_problems,
)


def validate_suite(suite: Suite) -> list[str]:
    """Apply every rule to a loaded suite."""
    return [problem for rule in RULES for problem in rule(suite)]


def selection_problems(suite: Suite) -> list[str]:
    """Check that the stored case lists are exactly what the selection rule produces."""
    return [
        f"The stored {split} cases differ from the selection rule; run the select-cases command."
        for split in SPLITS
        if suite.cases_in(split) != select_cases(suite, split)
    ]


def validate_directory(root: Path) -> list[str]:
    """Load a suite from disk and apply every rule, including the stored lists and fingerprints."""
    try:
        suite = load_suite(root)
    except (OSError, ValueError, ValidationError) as error:
        return [f"The suite could not be loaded: {error}"]
    problems = validate_suite(suite)
    if not problems:
        problems.extend(selection_problems(suite))
    problems.extend(freeze_problems(root))
    return problems
