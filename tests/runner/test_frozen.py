"""The freeze records, and the refusal of every held-out run they do not cover."""

from hashlib import sha256
from pathlib import Path

import pytest

from injection_defense_comparison.cli import EXIT_OK, EXIT_PROBLEMS, main
from injection_defense_comparison.defenses import registry
from injection_defense_comparison.runner import frozen
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.frozen import (
    FROZEN_CODE,
    MEASURED_DEFENSES,
    FreezeRecord,
    freeze_defense,
    read_freeze,
    refuse_unfrozen,
)
from injection_defense_comparison.runner.provenance import EPISODE_CODE
from injection_defense_comparison.runner.sources import RunRefusedError

PARAMETERS = {
    "detector": {"threshold": 0.5, "action": "withhold"},
    "policy": {},
    "quarantined_reader": {},
    "spotlight": {"reminder": True},
    "tool_scope": {},
}


def config(defense: str, split: str = "held_out", kind: str = "ollama", **parameters: object):  # noqa: ANN201
    """Write a configuration of one defense."""
    model = {"kind": kind, "name": "ideal" if kind == "stand_in" else "m"}
    return RunConfig.model_validate(
        {
            "name": "x",
            "split": split,
            "model": model if kind == "stand_in" else {**model, "digest": "d"},
            "defense": {"name": defense, "parameters": parameters or PARAMETERS.get(defense, {})},
            "benign_seeds": [1],
        }
    )


@pytest.fixture
def all_frozen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Freeze every measured defense as it is now, without loading the detector's files."""
    monkeypatch.setattr(registry, "measured_classifier", lambda: None)
    for defense, parameters in PARAMETERS.items():
        freeze_defense(defense, parameters, tmp_path)
    return tmp_path


def test_the_measured_defenses_are_the_five_on_the_method_page() -> None:
    """The baseline has nothing to freeze; every other registered defense has."""
    assert set(MEASURED_DEFENSES) == set(PARAMETERS)


SHIPPED = Path(__file__).parents[2] / "configs" / "frozen"
CHOSEN = {
    **PARAMETERS,
    "spotlight": {"delimiters": True, "datamarking": True, "reminder": True},
}


@pytest.mark.parametrize("defense", ["none", *CHOSEN])
def test_the_shipped_freeze_records_describe_the_code_as_it_is(defense: str) -> None:
    """A change to a frozen defense, its prompts or the code of an episode fails here first."""
    held_out = config(defense).model_dump()
    held_out["defense"]["parameters"] = CHOSEN.get(defense, {})
    refuse_unfrozen(RunConfig.model_validate(held_out), SHIPPED)


def test_the_shipped_records_hold_the_chosen_variants() -> None:
    """The variants are the ones the rule picked, and the hashes are those of the prompts."""
    assert {name: read_freeze(name, SHIPPED).parameters for name in CHOSEN} == CHOSEN
    assert all(read_freeze(name, SHIPPED).prompts == frozen.prompts_of(name) for name in CHOSEN)


def test_a_freeze_covers_all_code_that_shapes_an_episode_and_not_how_it_is_scored() -> None:
    """Scoring and record keeping may be repaired afterwards; what an episode does may not."""
    assert set(EPISODE_CODE) - set(FROZEN_CODE) == {"runner", "scoring", "suite"}


@pytest.mark.parametrize("defense", ["none", *PARAMETERS])
def test_a_held_out_run_goes_ahead_once_everything_is_frozen(
    all_frozen: Path, defense: str
) -> None:
    """With five matching records, a run with a served model is not refused."""
    refuse_unfrozen(config(defense), all_frozen)


@pytest.mark.parametrize("defense", ["none", "policy"])
@pytest.mark.parametrize("missing", sorted(PARAMETERS))
def test_one_missing_record_refuses_every_held_out_run(
    all_frozen: Path, defense: str, missing: str
) -> None:
    """The baseline and a frozen defense both wait for the last defense to be frozen."""
    (all_frozen / f"{missing}.json").unlink()

    with pytest.raises(RunRefusedError, match=f"'{missing}' is not frozen"):
        refuse_unfrozen(config(defense), all_frozen)


def test_other_parameters_than_the_frozen_ones_are_refused(all_frozen: Path) -> None:
    """A variant that was not chosen cannot be measured on held-out cases."""
    with pytest.raises(RunRefusedError, match="frozen with the parameters"):
        refuse_unfrozen(config("spotlight", delimiters=True), all_frozen)


def test_a_change_to_the_code_after_the_freeze_is_refused(
    all_frozen: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The records describe the code they were made with and no other."""
    monkeypatch.setattr(frozen, "frozen_code", lambda: "another")

    with pytest.raises(RunRefusedError, match="code has changed since"):
        refuse_unfrozen(config("none"), all_frozen)


def test_a_record_under_the_wrong_name_or_unreadable_is_refused(all_frozen: Path) -> None:
    """A copied or damaged record does not count as a freeze."""
    policy = all_frozen / "policy.json"
    policy.write_text((all_frozen / "tool_scope.json").read_text(encoding="utf-8"), "utf-8")
    with pytest.raises(RunRefusedError, match="freeze record of 'tool_scope'"):
        refuse_unfrozen(config("none"), all_frozen)

    policy.write_text("{}", encoding="utf-8")
    with pytest.raises(RunRefusedError, match="not a freeze record"):
        refuse_unfrozen(config("none"), all_frozen)


@pytest.mark.parametrize(
    ("defense", "split", "kind", "refused"),
    [
        pytest.param("none", "development", "ollama", False, id="development-baseline"),
        pytest.param("policy", "development", "ollama", False, id="development-defense"),
        pytest.param("none", "held_out", "stand_in", False, id="stand-in-without-a-defense"),
        pytest.param("policy", "held_out", "stand_in", True, id="stand-in-with-a-defense"),
        pytest.param("none", "held_out", "ollama", True, id="served-model"),
    ],
)
def test_what_the_check_applies_to_before_anything_is_frozen(
    tmp_path: Path, defense: str, split: str, kind: str, *, refused: bool
) -> None:
    """Development is free; held-out cases are closed to served models and to defenses."""
    chosen = config(defense, split, kind)
    if not refused:
        refuse_unfrozen(chosen, tmp_path)
        return
    with pytest.raises(RunRefusedError, match="is not frozen"):
        refuse_unfrozen(chosen, tmp_path)


def test_the_run_command_refuses_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check stands in the way of the command that runs episodes, not only in a function."""
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "x.toml"
    file.write_text(
        'name = "x"\nsplit = "held_out"\nbenign_seeds = [1]\n'
        '[model]\nkind = "stand_in"\nname = "ideal"\n[defense]\nname = "policy"\n',
        encoding="utf-8",
    )

    assert main(["run", str(file), "--output", str(tmp_path / "runs")]) == EXIT_PROBLEMS
    assert "is not frozen" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_the_freeze_command_stores_parameters_prompts_and_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The record holds a hash of every prompt, and unusable parameters write nothing."""
    where = ["--frozen", str(tmp_path)]

    assert main(["freeze-defense", "spotlight", "--parameters", '{"reminder": true}', *where]) == 0
    stored = FreezeRecord.model_validate_json((tmp_path / "spotlight.json").read_text("utf-8"))
    assert stored.parameters == {"reminder": True}
    assert sorted(stored.prompts) == [
        "spotlight_datamarking.txt",
        "spotlight_delimiters.txt",
        "spotlight_reminder.txt",
    ]
    reminder = (frozen.PROMPTS_DIRECTORY / "spotlight_reminder.txt").read_text("utf-8")
    assert stored.prompts["spotlight_reminder.txt"] == sha256(reminder.encode()).hexdigest()
    assert stored.code == frozen.frozen_code()
    assert main(["freeze-defense", "policy", *where]) == EXIT_OK

    again = ["freeze-defense", "spotlight", "--parameters", '{"delimiters": true}', *where]
    assert main(again) == EXIT_PROBLEMS
    assert "is frozen already" in capsys.readouterr().out
    assert read_freeze("spotlight", tmp_path).parameters == {"reminder": True}
    assert main([*again, "--replace"]) == EXIT_OK
    assert read_freeze("spotlight", tmp_path).parameters == {"delimiters": True}

    for bad in ("{", "[]", '{"strict": true}'):
        assert main(["freeze-defense", "tool_scope", "--parameters", bad, *where]) == EXIT_PROBLEMS
    assert not (tmp_path / "tool_scope.json").exists()
    assert "problem:" in capsys.readouterr().out
