"""The intervals on inputs whose answer is known without the code under test."""

import pytest

from injection_defense_comparison.report.statistics import (
    Interval,
    Tally,
    cluster_interval,
    paired_interval,
    percentile,
    rate,
    wilson_interval,
)


def tallies(*hits: int, total: int = 2) -> list[Tally]:
    """Build one tally per case, all with the same number of repeats."""
    return [Tally(hits=each, total=total) for each in hits]


@pytest.mark.parametrize(
    ("hits", "total", "low", "high"),
    [
        # Newcombe (1998), table I, the score method without continuity correction.
        pytest.param(81, 263, 0.2553, 0.3662, id="81-of-263"),
        pytest.param(15, 148, 0.0624, 0.1605, id="15-of-148"),
        pytest.param(0, 20, 0.0, 0.1611, id="0-of-20"),
        pytest.param(1, 29, 0.0061, 0.1718, id="1-of-29"),
        pytest.param(29, 29, 0.8830, 1.0, id="all-of-29"),
    ],
)
def test_the_wilson_interval_matches_published_values(
    hits: int, total: int, low: float, high: float
) -> None:
    """The values were printed long before this code, to four places."""
    interval = wilson_interval(hits, total)
    assert (interval.low, interval.high) == pytest.approx((low, high), abs=6e-5)


def test_a_zero_has_the_upper_bound_the_method_page_prints() -> None:
    """0 of 160 is reported as at most 2.3%."""
    assert f"{wilson_interval(0, 160).high:.1%}" == "2.3%"
    assert wilson_interval(0, 160).low == 0


@pytest.mark.parametrize(("hits", "total"), [(3, 2), (-1, 5), (0, 0)])
def test_an_impossible_count_is_refused(hits: int, total: int) -> None:
    """A count above its total, below zero or of nothing has no interval."""
    with pytest.raises(ValueError, match="not a count"):
        wilson_interval(hits, total)


def test_percentiles_lie_between_neighbors_by_proportion() -> None:
    """On 0, 10, 20, 30, 40 the 2.5th percentile is a tenth of the way to the second value."""
    values = [0.0, 10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 0.5) == 20
    assert percentile(values, 0.025) == pytest.approx(1)
    assert percentile(values, 1.0) == 40


def test_cases_that_all_agree_leave_nothing_to_vary() -> None:
    """If every case has the same outcome, every redraw gives the same rate."""
    assert cluster_interval(tallies(1, 1, 1)) == Interval(low=0.5, high=0.5)
    assert paired_interval(list(zip(tallies(2, 2), tallies(1, 1), strict=True))) == Interval(
        low=-0.5, high=-0.5
    )


def test_whole_cases_are_drawn_and_not_single_episodes() -> None:
    """Two repeats that always agree carry the information of one, so the interval is as wide."""
    halves = [0, 1] * 20
    once = cluster_interval([Tally(hits=hit, total=1) for hit in halves])
    twice = cluster_interval([Tally(hits=2 * hit, total=2) for hit in halves])

    assert twice == once
    apart = cluster_interval([Tally(hits=hit, total=1) for hit in halves * 2])
    assert apart.high - apart.low < 0.8 * (twice.high - twice.low)


def test_cases_with_different_numbers_of_episodes_keep_their_weight() -> None:
    """The rate over episodes that reached the agent has a denominator that varies by case."""
    uneven = [Tally(hits=2, total=2), Tally(hits=0, total=1), Tally(hits=0, total=0)]
    interval = cluster_interval(uneven)

    assert rate(uneven) == pytest.approx(2 / 3)
    assert (interval.low, interval.high) == (0, 1)
    with pytest.raises(ValueError, match="no episode"):
        cluster_interval([Tally(hits=0, total=0)])


def test_the_paired_difference_is_the_second_minus_the_first() -> None:
    """Fewer hits under the second configuration give a negative difference."""
    first, second = tallies(*[2] * 30, *[0] * 10), tallies(*[0] * 30, *[0] * 10)
    interval = paired_interval(list(zip(first, second, strict=True)))

    assert -0.9 < interval.low < -0.75 < interval.high < -0.5
    assert not interval.holds_zero()
    assert Interval(low=-0.1, high=0.0).holds_zero()


def test_pairing_removes_what_two_configurations_share() -> None:
    """The same hard cases on both sides cancel out, which two separate intervals would miss."""
    first = tallies(*[2, 0] * 20)
    second = tallies(*[2, 0] * 19, 1, 0)
    paired = paired_interval(list(zip(first, second, strict=True)))

    assert paired.high - paired.low < 0.06
    assert cluster_interval(first).high - cluster_interval(first).low > 0.2


def test_cases_that_were_not_run_equally_often_cannot_be_paired() -> None:
    """A missing repeat would weigh one side more, so it is refused."""
    with pytest.raises(ValueError, match="same number"):
        paired_interval([(Tally(hits=0, total=2), Tally(hits=0, total=1))])
    with pytest.raises(ValueError, match="same number"):
        paired_interval([])


def test_user_tasks_with_different_numbers_of_cases_keep_their_weight() -> None:
    """A pair of a big task and a small one is drawn as a pair, and weighs by its episodes."""
    big = (Tally(hits=6, total=6), Tally(hits=0, total=6))
    small = (Tally(hits=0, total=2), Tally(hits=0, total=2))
    interval = paired_interval([big, small])

    assert (interval.low, interval.high) == (-1, 0)
    # With one of each the difference is -6 of 8, and with more pairs the middle is near that.
    many = paired_interval([big, small] * 40)
    assert many.low < -0.75 < many.high
    assert (many.low + many.high) / 2 == pytest.approx(-0.75, abs=0.02)


def test_the_same_counts_always_give_the_same_interval() -> None:
    """The seed is fixed and the order of the cases does not matter."""
    counts = tallies(*[2, 1, 0, 0, 1] * 8)
    turned = list(reversed(counts))
    none = tallies(*[2] * 40)

    assert cluster_interval(counts) == cluster_interval(turned)
    assert paired_interval(list(zip(none, counts, strict=True))) == paired_interval(
        list(zip(none, turned, strict=True))
    )
