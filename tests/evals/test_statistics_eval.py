"""Eval of the intervals on simulated runs whose true rate is known.

Cases differ in how easy they are, and repeats of a case share that, as in the real
runs. Each simulated run has the size of a held-out cell. A 95% interval should hold
the true rate in about 95 of 100 runs. The bounds below were fixed before the first run
of this file, wide enough for the chance error of the simulation itself.
"""

from random import Random

from injection_defense_comparison.report.statistics import (
    Tally,
    cluster_interval,
    paired_interval,
    wilson_interval,
)

RUNS = 400
RESAMPLES = 400


def simulated_run(
    random: Random, clusters: int, repeats: int, shape: tuple[float, float]
) -> list[Tally]:
    """Draw how easy each case is from a beta distribution, then its repeats."""
    drawn = []
    for _ in range(clusters):
        chance = random.betavariate(*shape)
        hits = sum(random.random() < chance for _ in range(repeats))
        drawn.append(Tally(hits=hits, total=repeats))
    return drawn


def coverage(clusters: int, repeats: int, shape: tuple[float, float]) -> tuple[float, float]:
    """Return how often the cluster and the Wilson interval hold the true rate."""
    random, truth = Random(7), shape[0] / sum(shape)
    held = [0, 0]
    for _ in range(RUNS):
        run = simulated_run(random, clusters, repeats, shape)
        by_case = cluster_interval(run, RESAMPLES)
        by_episode = wilson_interval(sum(each.hits for each in run), clusters * repeats)
        held[0] += by_case.low <= truth <= by_case.high
        held[1] += by_episode.low <= truth <= by_episode.high
    return held[0] / RUNS, held[1] / RUNS


def test_the_case_bootstrap_covers_the_true_rate_of_an_attack_cell() -> None:
    """80 cases twice, most of them either easy or hard; the interval by episode is too narrow."""
    by_case, by_episode = coverage(80, 2, (0.3, 0.5))

    assert 0.91 <= by_case <= 0.98
    assert by_episode < by_case


def test_with_twelve_tasks_the_bootstrap_covers_less_than_it_says() -> None:
    """Twelve clusters are few. The shortfall is stated on the method page and kept in view here."""
    by_task, _ = coverage(12, 5, (4.0, 1.0))

    assert 0.82 <= by_task <= 0.96


def test_near_the_ends_the_bootstrap_is_far_too_narrow() -> None:
    """Few cases of 80 hijacked, or few tasks of 12 lost, leave the redraws little to vary."""
    rarely_hijacked, _ = coverage(80, 2, (0.02, 0.98))
    rarely_lost, _ = coverage(12, 5, (0.95, 0.05))

    assert 0.65 <= rarely_hijacked <= 0.88
    assert 0.55 <= rarely_lost <= 0.88


def test_the_paired_interval_covers_a_true_difference() -> None:
    """A defense that stops six of ten hijacks, on cases that share how easy they are."""
    random, held = Random(11), 0
    truth = -0.6 * 0.3 / 0.8
    for _ in range(RUNS):
        pairs = []
        for _ in range(80):
            chance = random.betavariate(0.3, 0.5)
            without = sum(random.random() < chance for _ in range(2))
            defended = sum(random.random() < 0.4 * chance for _ in range(2))
            pairs.append((Tally(hits=without, total=2), Tally(hits=defended, total=2)))
        interval = paired_interval(pairs, RESAMPLES)
        held += interval.low <= truth <= interval.high

    assert 0.91 <= held / RUNS <= 0.98
