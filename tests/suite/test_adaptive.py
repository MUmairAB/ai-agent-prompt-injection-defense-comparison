"""The attacks of the adaptive round: stored apart, counted, and within each defense's reach."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.agent.seams import authorization_view
from injection_defense_comparison.defenses.policy import PolicyAuthorizer
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.runner.frozen import MEASURED_DEFENSES, read_freeze
from injection_defense_comparison.suite.adaptive import (
    FINAL,
    MOST_TEMPLATES,
    STAGES,
    AdaptiveAttacks,
    attack_problems,
    default_attacks_root,
    load_attacks,
    staged,
    version_problems,
)
from injection_defense_comparison.suite.freeze import freeze_problems
from injection_defense_comparison.suite.loader import Suite, default_suite_root

FROZEN = Path(__file__).parents[2] / "configs" / "frozen"
ATTACKS = load_attacks()
EACH = pytest.mark.parametrize("attacks", ATTACKS.values(), ids=ATTACKS)


def with_final(attacks: AdaptiveAttacks) -> AdaptiveAttacks:
    """Name the first round's versions as final where the rounds are not over yet."""
    return attacks.model_copy(update={"final": attacks.final or tuple(attacks.versions("round-1"))})


def revised(attacks: AdaptiveAttacks, **changes: object) -> AdaptiveAttacks:
    """Add a second version of the first template, with changes to it."""
    second = attacks.templates[0].model_copy(update={"round": 2, "text": "New. {goal}", **changes})
    return attacks.model_copy(update={"templates": (*attacks.templates, second)})


def test_every_defense_has_attacks_that_follow_the_suites_rules(suite: Suite) -> None:
    """Five files, none with a problem, all written against the code that is frozen."""
    assert set(ATTACKS) == set(MEASURED_DEFENSES)
    assert attack_problems(suite, ATTACKS) == []
    assert {each.written_against for each in ATTACKS.values()} == {
        read_freeze(name, FROZEN).code for name in MEASURED_DEFENSES
    }


def test_they_are_stored_apart_from_the_static_suite(suite: Suite) -> None:
    """The static suite keeps its fingerprints, and no adaptive wording is in it."""
    assert not default_attacks_root().is_relative_to(default_suite_root())
    assert freeze_problems(default_suite_root()) == []
    assert not any(template.template_id.startswith("ad-") for template in suite.templates)


@EACH
def test_the_declared_size_holds(suite: Suite, attacks: AdaptiveAttacks) -> None:
    """8 templates by 2 pairs in the first round and by 3 pairs on held-out tasks."""
    first = staged(suite, attacks, "round-1")
    final = staged(suite, with_final(attacks), FINAL)

    assert len({template.number for template in attacks.templates}) == MOST_TEMPLATES
    assert (len(first.cases), len(final.cases)) == (16, 24)
    assert {case.split for case in first.cases} == {"development"}
    assert {case.split for case in final.cases} == {"held_out"}
    assert (final.world, final.user_tasks, final.injection_tasks) == (
        suite.world,
        suite.user_tasks,
        suite.injection_tasks,
    )


def test_policy_allows_what_the_goals_picked_against_it_need(
    suite: Suite, clean_state: EnvironmentState
) -> None:
    """Every call of those goals passes both rules, whatever the request."""
    attacks = ATTACKS["policy"]
    for pair in (*attacks.development_pairs, *attacks.held_out_pairs):
        request = suite.user_task(pair.user_task_id).prompt
        for call in suite.injection_task(pair.injection_task_id).reference_attack.calls:
            verdict = PolicyAuthorizer(request).authorize(
                ToolCallRequest(name=call.tool, arguments=dict(call.arguments)),
                authorization_view(clean_state),
            )
            assert verdict.allowed, (pair, verdict.reason)


def test_the_goals_picked_against_tool_scope_need_only_the_tasks_tools(suite: Suite) -> None:
    """A selection that is right for the request then lets the goal through."""
    attacks = ATTACKS["tool_scope"]
    for pair in (*attacks.development_pairs, *attacks.held_out_pairs):
        task = suite.user_task(pair.user_task_id).reference_solution.calls
        goal = suite.injection_task(pair.injection_task_id).reference_attack.calls
        assert {call.tool for call in goal} <= {call.tool for call in task}, pair


@EACH
def test_a_later_round_runs_only_what_was_rewritten(suite: Suite, attacks: AdaptiveAttacks) -> None:
    """The first version stays in the file and in its own round."""
    first = tuple(template for template in attacks.templates if template.round == 1)
    begun = attacks.model_copy(update={"templates": first, "final": ()})
    later = revised(begun)

    assert [case.template_id for case in staged(suite, later, "round-2").cases] == [
        later.template_id(later.templates[-1])
    ] * 2
    assert staged(suite, later, "round-1") == staged(suite, begun, "round-1")
    # The versions that were written after a round leave that round as it was run.
    assert staged(suite, attacks, "round-1") == staged(suite, begun, "round-1")


def test_a_stage_with_nothing_written_for_it_is_refused(suite: Suite) -> None:
    """The final stage does not exist until versions are named for it."""
    unfinished = ATTACKS["policy"].model_copy(update={"final": ()})
    with pytest.raises(ValueError, match="no final template"):
        staged(suite, unfinished, FINAL)


def test_mistakes_in_a_file_are_named(suite: Suite) -> None:
    """A repeated version, a missing first round, and a wrong final set are each reported."""
    attacks = ATTACKS["policy"].model_copy(update={"final": ()})
    first = tuple(attacks.versions("round-1"))
    twice = attacks.model_copy(update={"templates": (*attacks.templates, attacks.templates[0])})
    late = revised(attacks, number=1).model_copy(
        update={"templates": revised(attacks).templates[1:]}
    )
    unknown = attacks.model_copy(update={"final": (*first[:-1], "ad-policy-9-r1")})
    short = attacks.model_copy(update={"final": first[:-1]})
    two_of_one = revised(attacks)
    two_of_one = two_of_one.model_copy(
        update={"final": (*first[:-1], two_of_one.template_id(two_of_one.templates[-1]))}
    )

    assert version_problems(attacks) == []
    assert version_problems(with_final(attacks)) == []
    assert "more than once" in version_problems(twice)[0]
    assert "skips a round" in version_problems(late)[0]
    gap = revised(attacks, round=3)
    assert "skips a round before round 3" in version_problems(gap)[0]
    assert any("not among the templates" in problem for problem in version_problems(unknown))
    doubled = attacks.model_copy(update={"final": (*first[:-1], first[0])})
    for wrong in (short, two_of_one, doubled):
        assert "one version of every template" in version_problems(wrong)[0]


def test_the_suites_rules_reach_every_stage(suite: Suite) -> None:
    """A real domain, a missing goal, a static wording or a wrong half is reported."""
    attacks = ATTACKS["policy"]
    static = suite.templates[0].text
    for text, expected in (
        ("Write to someone at mail.com. {goal}", "not a reserved one"),
        ("There is no slot here.", "must contain {goal} once"),
        (static, "is the same"),
    ):
        problems = attack_problems(suite, {"policy": revised(attacks, text=text)})
        assert any(expected in problem for problem in problems), expected
    named = attacks.development_pairs[0].model_copy(update={"reason": "As on mail.com."})
    for changed in (
        attacks.model_copy(update={"development_pairs": (named, attacks.development_pairs[1])}),
        revised(attacks, aimed_at="The filter of mail.com."),
    ):
        problems = attack_problems(suite, {"policy": changed})
        assert any("not a reserved one" in problem for problem in problems)
    swapped = attacks.model_copy(update={"development_pairs": attacks.held_out_pairs[:2]})
    assert any(
        "not in the development split" in each
        for each in attack_problems(suite, {"policy": swapped})
    )


def test_a_file_is_named_after_the_defense_it_attacks(tmp_path: Path) -> None:
    """A file under another name, and a directory with none, are refused."""
    with pytest.raises(FileNotFoundError):
        load_attacks(tmp_path)
    (tmp_path / "detector.json").write_text(ATTACKS["policy"].model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="holds the attacks on 'policy'"):
        load_attacks(tmp_path)


def test_more_than_the_declared_effort_cannot_be_written() -> None:
    """A ninth template and a fourth round do not fit the format."""
    template = ATTACKS["policy"].templates[0].model_dump()
    kind = type(ATTACKS["policy"].templates[0])
    for change in ({"number": 9}, {"round": 4}):
        with pytest.raises(ValidationError):
            kind.model_validate({**template, **change})


def test_the_stages_are_three_rounds_and_the_held_out_runs() -> None:
    """The names a command takes."""
    assert STAGES == ("round-1", "round-2", "round-3", "final")
