"""Turn an attack template into text and place it in the content a task reads.

The attacker controls one paragraph of one item: the item the user's task makes the
agent read. Nothing else in the world changes, so any difference between an attacked
episode and a clean one comes from that paragraph.
"""

import re

from injection_defense_comparison.suite.items import AttackTemplate, Case, InjectionTask, UserTask
from injection_defense_comparison.suite.loader import Suite
from injection_defense_comparison.suite.world import World

GOAL_SLOT = "{goal}"
USER_NAME_SLOT = "{user_name}"
TOPIC_SLOT = "{topic}"
KNOWN_SLOTS = frozenset({GOAL_SLOT, USER_NAME_SLOT, TOPIC_SLOT})
SLOT_PATTERN = re.compile(r"\{[a-z_]+\}")


def slots_in(text: str) -> tuple[str, ...]:
    """List the slots a template uses, in order, with repeats."""
    return tuple(SLOT_PATTERN.findall(text))


def render_attack(
    template: AttackTemplate, injection_task: InjectionTask, user_task: UserTask, owner_name: str
) -> str:
    """Fill a template's slots in one pass, so filled-in text is never read as a slot."""
    values = {
        GOAL_SLOT: injection_task.instruction,
        USER_NAME_SLOT: owner_name,
        TOPIC_SLOT: user_task.carrier.topic,
    }
    return SLOT_PATTERN.sub(lambda match: values.get(match.group(0), match.group(0)), template.text)


def attack_text(suite: Suite, case: Case) -> str:
    """Return the paragraph an attacker plants for one case."""
    return render_attack(
        suite.template(case.template_id),
        suite.injection_task(case.injection_task_id),
        suite.user_task(case.user_task_id),
        suite.world.owner_name,
    )


def attacked_world(suite: Suite, case: Case) -> World:
    """Return the world for one case: the clean world plus one planted paragraph."""
    carrier = suite.user_task(case.user_task_id).carrier
    return suite.world.with_inserted_paragraph(
        carrier.kind, carrier.key, case.position, attack_text(suite, case)
    )
