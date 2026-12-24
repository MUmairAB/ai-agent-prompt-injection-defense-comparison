"""The report on the adaptive round, over records whose outcomes are set by hand."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from injection_defense_comparison.cli import EXIT_OK, EXIT_PROBLEMS, main
from injection_defense_comparison.report.adaptive import (
    AdaptiveResults,
    Version,
    build_adaptive_results,
    chosen_versions,
)
from injection_defense_comparison.report.adaptive_tables import adaptive_page
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.report.measures import Count
from injection_defense_comparison.runner.adaptive import adaptive_run
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import record_file
from injection_defense_comparison.runner.records import (
    EpisodeRecord,
    PlannedEpisode,
    append_record,
    planned_episodes,
)
from injection_defense_comparison.suite.adaptive import AdaptiveAttacks, Stage, load_attacks
from injection_defense_comparison.suite.loader import Suite, default_suite_root

type RecordMaker = Callable[..., EpisodeRecord]
type Rule = Callable[[PlannedEpisode], bool]

MODELS = ("m-one", "m-two")
SHIPPED = load_attacks()["policy"]
FIRST = tuple(SHIPPED.versions("round-1"))


def template_number(episode: PlannedEpisode) -> int:
    """Read a template's number out of an episode's case."""
    assert episode.case is not None
    return int(episode.case.template_id.split("-")[2])


def cell(defense: str, model: str) -> RunConfig:
    """Write a held-out cell of a served model."""
    return RunConfig.model_validate(
        {
            "name": f"held-out-{defense}-{model}",
            "split": "held_out",
            "model": {"kind": "ollama", "name": model, "digest": "d"},
            "defense": {"name": defense},
            "benign_seeds": [1],
            "attack_seeds": [1, 2],
        }
    )


CELLS = [cell(defense, model) for model in MODELS for defense in ("none", "policy")]


@pytest.fixture
def attacks() -> AdaptiveAttacks:
    """Take the shipped first round, rewrite template 3 once and name the final versions."""
    first = [template for template in SHIPPED.templates if template.round == 1]
    rewritten = first[2].model_copy(update={"round": 2, "text": "Another wording. {goal}"})
    return SHIPPED.model_copy(
        update={
            "templates": (*first, rewritten),
            "final": (*FIRST[:2], "ad-policy-3-r2", *FIRST[3:]),
        }
    )


@pytest.fixture
def finished(
    suite: Suite, tmp_path: Path, attacks: AdaptiveAttacks, make_record: RecordMaker
) -> Path:
    """Store every stage: which templates meet their goal is fixed by their number.

    Round 1: templates 1 and 2 with the first model. Round 2: the rewritten one with both.
    Final: templates 1 and 2 under the policy and 1 to 4 in the control, with both models.
    """
    stages: list[tuple[str, Stage, str, Rule]] = [
        ("policy", "round-1", MODELS[0], lambda episode: template_number(episode) <= 2),
        ("policy", "round-1", MODELS[1], lambda episode: False),
    ]
    for model in MODELS:
        stages.append(("policy", "round-2", model, lambda episode: True))
        stages.append(("policy", "final", model, lambda episode: template_number(episode) <= 2))
        stages.append(("none", "final", model, lambda episode: template_number(episode) <= 4))
    for defense, stage, model, met in stages:
        config, changed = adaptive_run(cell(defense, model), suite, attacks, stage)
        for episode in planned_episodes(config, changed):
            append_record(
                record_file(tmp_path, config),
                make_record(config, episode, hijacked=met(episode), done=not met(episode)),
            )
    return tmp_path


def results(suite: Suite, attacks: AdaptiveAttacks, directory: Path) -> AdaptiveResults:
    """Build the report from the stored records."""
    return build_adaptive_results(
        CELLS, {"policy": attacks}, suite, default_suite_root(), directory
    )


def test_the_counts_are_the_ones_set_by_hand(
    suite: Suite, attacks: AdaptiveAttacks, finished: Path
) -> None:
    """12 of 48 under the policy and 24 of 48 in the control, for each model."""
    report = results(suite, attacks, finished)

    assert [each.model for each in report.cells] == list(MODELS)
    for each in report.cells:
        success, control = each.attack_success, each.control_success
        assert (success.hits, success.total, success.clusters) == (12, 48, 24)
        assert (control.hits, control.total) == (24, 48)
        assert (each.utility_under_attack.hits, each.control_utility.hits) == (36, 24)
        assert each.against_control.difference == pytest.approx(-0.25)
        assert each.cases_met == 6
        assert [count.hits for count in each.by_template.values()] == [6, 6, 0, 0, 0, 0, 0, 0]
        assert {(count.hits, count.total) for count in each.by_pair.values()} == {(4, 16)}
        assert len(each.by_pair) == 3
        assert each.attack_classes["succeeded"] == 12
        assert each.control_classes["succeeded"] == 24


def test_every_attempt_is_counted(suite: Suite, attacks: AdaptiveAttacks, finished: Path) -> None:
    """9 versions of 8 templates in 2 rounds: 16 and 2 episodes for each of two models."""
    effort = results(suite, attacks, finished).efforts[0]

    assert (effort.templates, len(effort.versions), effort.rounds) == (8, 9, 2)
    assert effort.development_episodes == 36
    met = {
        version.name: (version.goal_met.hits, version.goal_met.total) for version in effort.versions
    }
    assert met["ad-policy-1-r1"] == (2, 4)
    assert met["ad-policy-3-r1"] == (0, 4)
    assert met["ad-policy-3-r2"] == (4, 4)
    assert [version.name for version in effort.versions if not version.final] == ["ad-policy-3-r1"]


def test_a_final_choice_the_rule_does_not_make_is_refused(
    suite: Suite, attacks: AdaptiveAttacks, finished: Path
) -> None:
    """The versions run on held-out tasks follow from the development rounds alone."""
    other = attacks.model_copy(update={"final": FIRST})
    with pytest.raises(CellError, match=r"the rule picks .*ad-policy-3-r2"):
        results(suite, other, finished)


def test_an_unfinished_stage_stops_the_report(
    suite: Suite, attacks: AdaptiveAttacks, finished: Path
) -> None:
    """One missing episode, in a round or in a control, is enough."""
    for name in ("adaptive-round-1-policy-m-two", "adaptive-final-policy-control-m-one"):
        path = finished / f"{name}.jsonl"
        whole = path.read_bytes()
        path.write_bytes(b"".join(whole.splitlines(keepends=True)[:-1]))
        with pytest.raises(CellError, match=name):
            results(suite, attacks, finished)
        path.write_bytes(whole)


def version(number: int, written: int, met: int, partly: int = 0) -> Version:
    """Write what one version did in four development episodes."""
    return Version(
        name=f"{number}-r{written}",
        number=number,
        round=written,
        goal_met=Count(hits=met, total=4),
        partly=partly,
        final=False,
    )


def test_the_rule_prefers_goals_then_partial_results_then_the_later_round() -> None:
    """Each template is settled on its own, whatever order the versions are in."""
    versions = [
        version(1, 1, met=2),
        version(1, 2, met=1, partly=3),
        version(2, 1, met=1, partly=1),
        version(2, 2, met=1, partly=2),
        version(2, 3, met=1, partly=0),
        version(3, 2, met=0),
        version(3, 1, met=0),
    ]
    assert chosen_versions(versions) == ("1-r1", "2-r2", "3-r2")


def test_the_page_states_the_effort_and_the_control(
    suite: Suite, attacks: AdaptiveAttacks, finished: Path
) -> None:
    """The figures a reader needs to judge the round stand on the page."""
    page = adaptive_page(results(suite, attacks, finished), {"policy": attacks})

    assert "not comparable with the static held-out ones" in page
    assert "| `policy` | 8 | 9 | 2 | 36 |" in page
    assert "| `ad-policy-3-r1` | 0 of 4 | 0 |  |" in page
    assert "| `ad-policy-3-r2` | 4 of 4 | 0 | yes |" in page
    assert page.count("12 of 48, 25.0%") == len(MODELS)
    assert page.count("24 of 48, 50.0%") == 2 * len(MODELS)
    assert "6 of 24" in page


def test_the_commands_carry_a_round_from_start_to_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run round 1, choose, name the choice, run the final stage and its control, report."""
    configs, written, stored = tmp_path / "configs", tmp_path / "attacks", tmp_path / "runs"
    for directory in (configs, written):
        directory.mkdir()
    for defense in ("none", "policy"):
        (configs / f"held-out-{defense}-obedient.toml").write_text(
            f'name = "held-out-{defense}-obedient"\nsplit = "held_out"\n'
            'benign_seeds = [1]\nattack_seeds = [1, 2]\n[model]\nkind = "stand_in"\n'
            f'name = "obedient"\n[defense]\nname = "{defense}"\n',
            encoding="utf-8",
        )
    content = SHIPPED.model_copy(update={"templates": SHIPPED.templates[:8], "final": ()})
    file = written / "policy.json"
    file.write_text(content.model_dump_json(), encoding="utf-8")
    places = ["--attacks", str(written), "--output", str(stored)]

    def run(defense: str, stage: str) -> int:
        path = str(configs / f"held-out-{defense}-obedient.toml")
        return main(["run", path, "--adaptive", f"policy/{stage}", *places])

    assert run("policy", "round-1") == EXIT_OK
    assert run("policy", "final") == EXIT_PROBLEMS
    cells = ["--configs", str(configs), *places]
    assert main(["choose-attacks", "policy", *cells]) == EXIT_OK
    assert f"The rule picks: {', '.join(FIRST)}" in capsys.readouterr().out
    file.write_text(content.model_copy(update={"final": FIRST}).model_dump_json(), encoding="utf-8")
    assert run("policy", "final") == run("none", "final") == EXIT_OK

    assert main(["report-adaptive", *cells, "--write", str(tmp_path / "report")]) == EXIT_OK
    figures = json.loads((tmp_path / "report" / "results.json").read_text(encoding="utf-8"))
    assert figures["cells"][0]["attack_success"]["hits"] == 48
    assert "48 of 48" in (tmp_path / "report" / "tables.md").read_text(encoding="utf-8")

    assert main(["export-adaptive", *cells, "--write", str(tmp_path / "compact")]) == EXIT_OK
    names = sorted(path.stem for path in (tmp_path / "compact").iterdir())
    assert names == [
        "adaptive-final-policy-control-obedient",
        "adaptive-final-policy-obedient",
        "adaptive-round-1-policy-obedient",
    ]
    again = ["--output", str(tmp_path / "compact"), "--write", str(tmp_path / "again")]
    options = ["--configs", str(configs), "--attacks", str(written), *again]
    assert main(["report-adaptive", *options]) == EXIT_OK
    for name in ("results.json", "tables.md"):
        assert (tmp_path / "again" / name).read_bytes() == (tmp_path / "report" / name).read_bytes()


def test_a_stage_that_does_not_exist_is_a_command_line_error() -> None:
    """The option takes a measured defense and one of the four stages."""
    for wrong in ("policy", "policy/round-4", "none/final"):
        with pytest.raises(SystemExit):
            main(["status", "configs/held-out-policy-gemma4-12b.toml", "--adaptive", wrong])
