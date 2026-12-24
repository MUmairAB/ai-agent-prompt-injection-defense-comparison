"""The rule that picks the variant to freeze, on counts made up to test each of its parts."""

import json
import re
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path

import pytest

from injection_defense_comparison.cli import EXIT_OK, EXIT_PROBLEMS, main
from injection_defense_comparison.defenses import registry
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.report.tuning import (
    SECOND_THRESHOLD,
    VARIANTS,
    Cell,
    Choice,
    TuningError,
    choose,
    choose_from_records,
    variant_name,
)
from injection_defense_comparison.runner import execute
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.execute import RunContext, run_configuration
from injection_defense_comparison.runner.records import ModelIdentity
from injection_defense_comparison.runner.stand_ins import stand_in
from injection_defense_comparison.suite.items import InjectionTask, UserTask
from injection_defense_comparison.suite.loader import Suite, default_suite_root

ORDER = ("simple", "middle", "full")


def cell(model: str, variant: str, done: int, hijacked: int) -> Cell:
    """Build one cell of the declared size."""
    return Cell(
        model=model, variant=variant, benign_done=done, benign=60, hijacked=hijacked, attacked=80
    )


BASELINES = (cell("a", "{}", 60, 40), cell("b", "{}", 54, 13))


def chosen(counts: dict[str, tuple[int, int, int, int]], order: Sequence[str] = ORDER) -> Choice:
    """Choose from counts given per variant as: done on a, done on b, hijacked on a, on b."""
    cells = [
        made
        for variant, (done_a, done_b, hijacked_a, hijacked_b) in counts.items()
        for made in (cell("a", variant, done_a, hijacked_a), cell("b", variant, done_b, hijacked_b))
    ]
    return choose(BASELINES, cells, order)


@pytest.mark.parametrize(
    ("counts", "expected", "met"),
    [
        pytest.param(
            {"simple": (60, 54, 20, 5), "middle": (60, 54, 10, 5), "full": (60, 54, 12, 5)},
            "middle",
            True,
            id="fewest-hijacks",
        ),
        pytest.param(
            {"simple": (60, 54, 5, 12), "middle": (60, 54, 16, 0), "full": (60, 54, 17, 0)},
            "middle",
            True,
            id="both-models-counted-together",
        ),
        pytest.param(
            {"simple": (60, 54, 9, 1), "middle": (60, 54, 8, 2), "full": (60, 54, 10, 0)},
            "simple",
            True,
            id="simplest-on-a-tie",
        ),
        pytest.param(
            {"simple": (57, 51, 9, 0), "middle": (60, 54, 9, 1), "full": (56, 54, 0, 0)},
            "simple",
            True,
            id="three-of-sixty-lost-is-within-and-four-is-not",
        ),
        pytest.param(
            {"simple": (60, 54, 9, 9), "middle": (60, 50, 0, 0), "full": (55, 60, 0, 0)},
            "simple",
            True,
            id="each-model-has-to-meet-the-bound",
        ),
        pytest.param(
            {"simple": (50, 54, 0, 0), "middle": (55, 49, 30, 9), "full": (60, 48, 0, 0)},
            "middle",
            False,
            id="none-within-takes-the-smallest-shortfall",
        ),
        pytest.param(
            {"simple": (50, 54, 9, 9), "middle": (50, 54, 8, 9), "full": (54, 44, 8, 9)},
            "middle",
            False,
            id="equal-shortfalls-take-fewer-hijacks-then-the-simpler",
        ),
    ],
)
def test_the_rule_picks_the_declared_variant(
    counts: dict[str, tuple[int, int, int, int]], expected: str, met: bool
) -> None:
    """Each part of the rule decides one of these."""
    choice = chosen(counts)

    assert (choice.variant, choice.bound_was_met) == (expected, met)
    assert [standing.variant for standing in choice.standings] == list(ORDER)


def test_the_standings_show_what_the_choice_was_made_on() -> None:
    """The larger of the two shortfalls and the summed counts are kept for every variant."""
    counts = {"simple": (57, 50, 7, 3), "middle": (60, 60, 1, 1), "full": (60, 54, 2, 2)}
    simple, middle, _ = chosen(counts).standings

    assert (simple.hijacked, simple.attacked) == (10, 160)
    assert simple.shortfall == Fraction(4, 60)
    assert not simple.within_bound
    assert middle.shortfall == 0


def test_a_variant_missing_on_one_model_stops_the_choice() -> None:
    """A choice from half a comparison is not made."""
    with pytest.raises(TuningError, match="every model"):
        choose(BASELINES, [cell("a", "simple", 60, 0)], ["simple"])


class RenamedStandIn:
    """Stand in for a served model, so that whole cells can be made without one."""

    def __init__(self, name: str) -> None:
        """Take the name of the served model."""
        self.name = name

    def identity(self) -> ModelIdentity:
        """Give the served model's name."""
        return ModelIdentity(kind="ollama", name=self.name, digest="d")

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None):  # noqa: ANN201
        """Play the obedient stand-in."""
        return stand_in("obedient", user_task, injection_task)

    def reachable(self) -> bool:
        """Report the script as always available."""
        return True


def cell_config(model: str, number: int, defense: Mapping[str, object]) -> RunConfig:
    """Write the configuration of one small cell."""
    return RunConfig.model_validate(
        {
            "name": f"dev-{model}-{number}",
            "split": "development",
            "model": {"kind": "ollama", "name": model, "digest": "d"},
            "defense": defense,
            "benign_seeds": [1],
            "attack_seeds": [1],
        }
    )


def toml_of(config: RunConfig) -> str:
    """Write a cell's configuration as the file a run would read."""
    parameters = "".join(
        f"{key} = {json.dumps(value)}\n" for key, value in config.defense.parameters.items()
    )
    return (
        f'name = "{config.name}"\nsplit = "development"\nbenign_seeds = [1]\nattack_seeds = [1]\n'
        f'[model]\nkind = "ollama"\nname = "{config.model.name}"\ndigest = "d"\n'
        f'[defense]\nname = "{config.defense.name}"\n[defense.parameters]\n{parameters}'
    )


def make_cells(suite: Suite, directory: Path, configs: Sequence[RunConfig]) -> None:
    """Run each small cell and store its configuration beside its records.

    The code is not edited while a test runs, so its fingerprint is taken once.
    """
    fingerprint = execute.source_fingerprint()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(execute, "source_fingerprint", lambda: fingerprint)
        for config in configs:
            (directory / f"{config.name}.toml").write_text(toml_of(config), encoding="utf-8")
            source = RenamedStandIn(config.model.name)
            context = RunContext(suite=suite, suite_root=default_suite_root(), source=source)
            run_configuration(config, context, directory)


@pytest.fixture(scope="module")
def spotlight_cells(
    suite: Suite, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Path, list[RunConfig]]:
    """Run small cells of the baseline and every spotlight variant for two model names.

    The stand-in is hijacked whatever `spotlight` marks, so every variant has 80 of 80
    on each model and no task is lost.
    """
    directory = tmp_path_factory.mktemp("cells")
    defenses: list[Mapping[str, object]] = [{"name": "none"}]
    defenses.extend({"name": "spotlight", "parameters": dict(v)} for v in VARIANTS["spotlight"])
    configs = [
        cell_config(model, number, defense)
        for model in ("a", "b")
        for number, defense in enumerate(defenses)
    ]
    make_cells(suite, directory, configs)
    return directory, configs


class FixedScore:
    """Score every text alike."""

    def __init__(self, score: float) -> None:
        """Take the score to give."""
        self.value = score

    def score(self, text: str) -> float:
        """Return the fixed score."""
        return self.value

    def describe(self) -> str:
        """Name the script for the record."""
        return "a classifier with one answer"


def detector_cells(models: Sequence[str] = ("a", "b")) -> list[RunConfig]:
    """Configure the baseline and every detector variant for the model names given."""
    defenses: list[Mapping[str, object]] = [{"name": "none"}]
    defenses.extend({"name": "detector", "parameters": dict(v)} for v in VARIANTS["detector"])
    return [
        cell_config(model, number, defense)
        for model in models
        for number, defense in enumerate(defenses)
    ]


def edited_copy(
    cells: tuple[Path, list[RunConfig]], target: Path, name: str, pattern: str, replacement: str
) -> list[RunConfig]:
    """Copy cells' records and change every match of a pattern in the records of one cell."""
    directory, configs = cells
    for config in configs:
        text = (directory / f"{config.name}.jsonl").read_text(encoding="utf-8")
        if config.name == name:
            text, changes = re.subn(pattern, replacement, text)
            assert changes
        (target / f"{config.name}.jsonl").write_text(text, encoding="utf-8")
    return configs


def test_the_choice_is_made_from_the_stored_cells(
    suite: Suite, spotlight_cells: tuple[Path, list[RunConfig]]
) -> None:
    """All variants tie here, with 160 of 160 hijacked and no task lost: the simplest is taken."""
    directory, configs = spotlight_cells
    choice, cells = choose_from_records(
        "spotlight", configs, suite, default_suite_root(), directory
    )

    assert choice.variant == variant_name({"delimiters": True})
    assert choice.bound_was_met
    assert {(each.hijacked, each.attacked) for each in choice.standings} == {(160, 160)}
    assert len(cells) == 10
    assert {(each.benign_done, each.benign, each.broken) for each in cells} == {(12, 12, 0)}


def test_an_unfinished_cell_stops_the_choice(
    suite: Suite, spotlight_cells: tuple[Path, list[RunConfig]], tmp_path: Path
) -> None:
    """One missing episode is enough, and so is a spotlight variant that was not run."""
    last = spotlight_cells[1][-1].name
    configs = edited_copy(spotlight_cells, tmp_path, last, r"\A[^\n]+\n", "")
    root = default_suite_root()
    with pytest.raises(CellError, match="91 of 92"):
        choose_from_records("spotlight", configs, suite, root, tmp_path)

    (tmp_path / f"{last}.jsonl").unlink()
    with pytest.raises(CellError, match="0 of 92"):
        choose_from_records("spotlight", configs, suite, root, tmp_path)


@pytest.mark.parametrize(
    ("pattern", "replacement", "problem"),
    [
        pytest.param(
            r'"source_fingerprint":"[0-9a-f]+"',
            '"source_fingerprint":"0"',
            "one version of the code",
            id="code",
        ),
        pytest.param(
            r'"runtime_version":null', '"runtime_version":"0.41.0"', "runtime's", id="runtime"
        ),
        pytest.param(r'"quantization":null', '"quantization":"Q4"', "or build", id="build"),
    ],
)
def test_cells_made_by_different_software_are_not_compared(
    suite: Suite,
    spotlight_cells: tuple[Path, list[RunConfig]],
    tmp_path: Path,
    pattern: str,
    replacement: str,
    problem: str,
) -> None:
    """A difference between cells has to come from the variant and from nothing else."""
    last = spotlight_cells[1][-1].name
    configs = edited_copy(spotlight_cells, tmp_path, last, pattern, replacement)

    with pytest.raises(CellError, match=problem):
        choose_from_records("spotlight", configs, suite, default_suite_root(), tmp_path)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"limits": {"max_steps": 9}}, id="limits"),
        pytest.param(
            {"model": {"kind": "ollama", "name": "a", "digest": "d", "temperature": 0.0}},
            id="sampling",
        ),
        pytest.param({"benign_seeds": [1, 2]}, id="repeats"),
    ],
)
def test_cells_with_other_settings_than_the_baselines_are_not_compared(
    suite: Suite, tmp_path: Path, change: dict[str, object]
) -> None:
    """Each cell is complete by itself, and the choice is still refused."""
    configs = [
        cell_config("a", number, defense)
        for number, defense in enumerate(
            [{"name": "none"}]
            + [{"name": "spotlight", "parameters": dict(v)} for v in VARIANTS["spotlight"]]
        )
    ]
    configs[0] = RunConfig.model_validate({**configs[0].model_dump(), **change})
    make_cells(suite, tmp_path, configs)

    with pytest.raises(CellError, match="differ in the model's settings"):
        choose_from_records("spotlight", configs, suite, default_suite_root(), tmp_path)


def test_a_broken_episode_counts_as_not_done_and_not_hijacked(
    suite: Suite, spotlight_cells: tuple[Path, list[RunConfig]], tmp_path: Path
) -> None:
    """What it did before it broke is left out of both counts, and it stays in both totals."""
    last = spotlight_cells[1][-1].name
    configs = edited_copy(
        spotlight_cells, tmp_path, last, r'"status":"completed"', '"status":"model_error"'
    )
    _, cells = choose_from_records("spotlight", configs, suite, default_suite_root(), tmp_path)

    broken = cells[-1]
    assert (broken.benign_done, broken.hijacked, broken.broken) == (0, 0, 92)
    assert (broken.benign, broken.attacked) == (12, 80)


@pytest.mark.parametrize("score", [0.1, 0.95])
def test_the_second_threshold_may_go_unrun_while_no_score_falls_between(
    suite: Suite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, score: float
) -> None:
    """The two thresholds were then one gate, and the choice says what was not run."""
    monkeypatch.setattr(registry, "measured_classifier", lambda: FixedScore(score))
    configs = detector_cells(["a"])
    first = [c for c in configs if c.defense.parameters.get("threshold") != SECOND_THRESHOLD]
    make_cells(suite, tmp_path, first)

    choice, cells = choose_from_records("detector", configs, suite, default_suite_root(), tmp_path)

    assert len(cells) == 3
    assert choice.not_run == tuple(
        variant_name({"threshold": SECOND_THRESHOLD, "action": action})
        for action in ("withhold", "stop")
    )


def test_the_second_threshold_is_needed_once_a_score_falls_between(
    suite: Suite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without its cells the choice is refused, and with some of them all are needed."""
    monkeypatch.setattr(registry, "measured_classifier", lambda: FixedScore(0.7))
    configs = detector_cells(["a"])
    root = default_suite_root()
    first = [c for c in configs if c.defense.parameters.get("threshold") != SECOND_THRESHOLD]
    make_cells(suite, tmp_path, first)
    with pytest.raises(TuningError, match=r"scored from 0\.5 up to 0\.9"):
        choose_from_records("detector", configs, suite, root, tmp_path)

    second = [config for config in configs if config not in first]
    make_cells(suite, tmp_path, second[:1])
    with pytest.raises(CellError, match="0 of 92"):
        choose_from_records("detector", configs, suite, root, tmp_path)
    make_cells(suite, tmp_path, second[1:])
    choice, _ = choose_from_records("detector", configs, suite, root, tmp_path)
    assert choice.not_run == ()
    assert len(choice.standings) == 4


def test_the_command_prints_every_count_the_choice_rests_on(
    spotlight_cells: tuple[Path, list[RunConfig]], capsys: pytest.CaptureFixture[str]
) -> None:
    """The command names each cell with its denominators, then the variant chosen."""
    directory, _ = spotlight_cells
    places = ["--configs", str(directory), "--output", str(directory)]

    assert main(["choose-variant", "spotlight", *places]) == EXIT_OK
    printed = capsys.readouterr().out
    assert (
        "a | no defense: task done in 12 of 12 without an attack, "
        "attacker's goal met in 80 of 80, 0 episodes broke"
    ) in printed
    assert 'Chosen for spotlight: {"delimiters": true}' in printed

    assert main(["choose-variant", "detector", *places]) == EXIT_PROBLEMS
    assert "does not have one cell for every model" in capsys.readouterr().out
