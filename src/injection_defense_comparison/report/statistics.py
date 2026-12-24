"""Intervals for rates that were measured on repeated cases, as the method page declares them.

Repeats of one case are not independent, so the bootstrap draws whole cases with all
their repeats. A case, or a user task, is a `Tally` here: how many of its episodes had
the outcome and how many there were. All intervals are 95%.
"""

import math
from collections.abc import Callable, Sequence
from random import Random

from injection_defense_comparison.environment.state import Record

RESAMPLES = 10_000
BOOTSTRAP_SEED = 20_261_224
CONFIDENCE = 0.95
# The two-sided 95% point of the normal distribution.
NORMAL_POINT = 1.959963984540054


class Tally(Record):
    """How often an outcome occurred in the episodes of one case or one task."""

    hits: int
    total: int


class Interval(Record):
    """The two ends of a 95% interval, as fractions."""

    low: float
    high: float

    def holds_zero(self) -> bool:
        """Say whether zero lies in the interval, its ends included."""
        return self.low <= 0 <= self.high


def rate(tallies: Sequence[Tally]) -> float:
    """Return the share of all episodes that had the outcome."""
    return sum(tally.hits for tally in tallies) / sum(tally.total for tally in tallies)


def wilson_interval(hits: int, total: int) -> Interval:
    """Return the Wilson interval of a count, which treats every episode as independent."""
    if not 0 <= hits <= total or total == 0:
        raise ValueError(f"{hits} of {total} is not a count of episodes.")
    share, squared = hits / total, NORMAL_POINT**2
    middle = (share + squared / (2 * total)) / (1 + squared / total)
    spread = (
        NORMAL_POINT
        * math.sqrt(share * (1 - share) / total + squared / (4 * total**2))
        / (1 + squared / total)
    )
    # At the two extremes one end is exactly 0 or 1; rounding must not move it past.
    low = 0.0 if hits == 0 else max(0.0, middle - spread)
    high = 1.0 if hits == total else min(1.0, middle + spread)
    return Interval(low=low, high=high)


def percentile(ordered: Sequence[float], share: float) -> float:
    """Return a percentile of values in rising order, between neighbors by proportion."""
    place = share * (len(ordered) - 1)
    below = math.floor(place)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (place - below)


def resampled(draw: Callable[[Random], float], resamples: int) -> Interval:
    """Repeat a draw from the fixed seed and return the middle 95% of what it gives."""
    random = Random(BOOTSTRAP_SEED)
    values = sorted(draw(random) for _ in range(resamples))
    tail = (1 - CONFIDENCE) / 2
    return Interval(low=percentile(values, tail), high=percentile(values, 1 - tail))


def cluster_interval(tallies: Sequence[Tally], resamples: int = RESAMPLES) -> Interval:
    """Return the interval of a rate from redrawing whole cases with their repeats."""
    present = [tally for tally in tallies if tally.total]
    if not present:
        raise ValueError("There is no episode to draw from.")

    def draw(random: Random) -> float:
        return rate(random.choices(present, k=len(present)))

    if len({tally.total for tally in present}) > 1:
        return resampled(draw, resamples)
    # With equally many repeats per case the denominator is fixed, which saves most of the time.
    # In rising order, so that equal counts get equal intervals whatever the cases are called.
    hits = sorted(tally.hits for tally in present)
    episodes = sum(tally.total for tally in present)
    return resampled(lambda random: sum(random.choices(hits, k=len(hits))) / episodes, resamples)


def paired_interval(pairs: Sequence[tuple[Tally, Tally]], resamples: int = RESAMPLES) -> Interval:
    """Return the interval of the second rate minus the first, redrawing clusters in pairs.

    Each pair is one case, or one user task with all its cases, under two configurations.
    Both have to have run it equally often, so that it weighs the same on both sides.
    """
    if not pairs or any(first.total != second.total or not first.total for first, second in pairs):
        raise ValueError("Every case needs the same number of episodes under both configurations.")
    changes = sorted((second.hits - first.hits, first.total) for first, second in pairs)

    def draw(random: Random) -> float:
        drawn = random.choices(changes, k=len(changes))
        return sum(change for change, _ in drawn) / sum(total for _, total in drawn)

    return resampled(draw, resamples)
