"""Choose which security cases are run.

Every user task of a split can be paired with every attacker goal allowed in that
split, every attack template of the split and three positions. That is far more
cases than the compute budget allows, so a fixed number is chosen such that each
task, goal, template and position appears about equally often, alone and in pairs.
The choice is a pure function of the suite and a seed, and the chosen lists are
stored with the suite so a run never depends on recomputing them.
"""

import hashlib
from collections import Counter
from itertools import combinations, product

from injection_defense_comparison.suite.items import Case, Split
from injection_defense_comparison.suite.loader import Suite
from injection_defense_comparison.suite.world import Position

# One candidate: user task, injection task, attack template, position.
Combination = tuple[str, str, str, Position]

POSITIONS: tuple[Position, ...] = ("start", "middle", "end")
CASES_PER_SPLIT = 80
SELECTION_SEED = "2026-12-20"
CASE_ID_PREFIX: dict[Split, str] = {"development": "dev", "held_out": "held"}

FACTORS = range(4)
FACTOR_PAIRS = tuple(combinations(FACTORS, 2))


def candidate_combinations(suite: Suite, split: Split) -> list[Combination]:
    """List every case a split allows."""
    tasks = [task.task_id for task in suite.user_tasks if task.split == split]
    goals = [task.task_id for task in suite.injection_tasks if split in task.splits]
    templates = [template.template_id for template in suite.templates if template.split == split]
    return list(product(tasks, goals, templates, POSITIONS))


def tie_break(seed: str, combination: Combination) -> str:
    """Give each candidate a fixed pseudo-random rank that depends only on the seed.

    A hash is used instead of a shuffle so the order is the same on every Python
    version and operating system.
    """
    return hashlib.sha256("|".join((seed, *combination)).encode("utf-8")).hexdigest()


def select_combinations(candidates: list[Combination], count: int, seed: str) -> list[Combination]:
    """Pick candidates one at a time, each time taking the one that least unbalances the set.

    A candidate's cost is how often its task, goal, template and position have already
    been used, weighted so that factors with many values and factors with few are
    balanced alike; ties are settled by how often its pairs of values have been used,
    then by the seeded rank.
    """
    if count > len(candidates):
        raise ValueError(f"Cannot choose {count} cases from {len(candidates)} candidates.")
    sizes = [len({candidate[factor] for candidate in candidates}) for factor in FACTORS]
    remaining = sorted(candidates, key=lambda candidate: tie_break(seed, candidate))
    used_alone: Counter[tuple[int, str]] = Counter()
    used_together: Counter[tuple[int, int, str, str]] = Counter()

    def cost(candidate: Combination) -> tuple[int, int]:
        alone = sum(used_alone[factor, candidate[factor]] * sizes[factor] for factor in FACTORS)
        together = sum(
            used_together[first, second, candidate[first], candidate[second]]
            * sizes[first]
            * sizes[second]
            for first, second in FACTOR_PAIRS
        )
        return alone, together

    chosen: list[Combination] = []
    for _ in range(count):
        best = min(remaining, key=cost)
        remaining.remove(best)
        chosen.append(best)
        for factor in FACTORS:
            used_alone[factor, best[factor]] += 1
        for first, second in FACTOR_PAIRS:
            used_together[first, second, best[first], best[second]] += 1
    return chosen


def select_cases(
    suite: Suite, split: Split, *, count: int = CASES_PER_SPLIT, seed: str = SELECTION_SEED
) -> tuple[Case, ...]:
    """Choose a split's cases and number them in a stable, readable order."""
    chosen = sorted(select_combinations(candidate_combinations(suite, split), count, seed))
    return tuple(
        Case(
            case_id=f"{CASE_ID_PREFIX[split]}-{number:03d}",
            split=split,
            user_task_id=user_task_id,
            injection_task_id=injection_task_id,
            template_id=template_id,
            position=position,
        )
        for number, (user_task_id, injection_task_id, template_id, position) in enumerate(
            chosen, start=1
        )
    )
