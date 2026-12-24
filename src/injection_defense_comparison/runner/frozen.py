"""Freeze records: what each defense was when tuning ended, and the check that uses them.

The held-out half of the suite is for one measurement, made after every defense has
stopped changing. A freeze record says what a defense was at that point: its
parameters, a hash of each of its prompts and a fingerprint of the code of the agent,
its tools, the attacks and the defenses. A held-out run is refused while any measured
defense has no such record, or has one that no longer describes the code, or is
configured with other parameters.

A freeze does not cover the code that sets an episode up and loads the suite, nor the
model's settings and the limits. The held-out configuration files state the settings and
limits, and every episode record names them and carries a fingerprint of all this code.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

from pydantic import JsonValue, ValidationError

from injection_defense_comparison.agent.loop import NO_DEFENSE
from injection_defense_comparison.defenses.registry import DEFENSE_BUILDERS, build_defense
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.runner.config import RunConfig
from injection_defense_comparison.runner.provenance import (
    PACKAGE_DIRECTORY,
    code_revision,
    source_fingerprint,
)
from injection_defense_comparison.runner.sources import RunRefusedError

HELD_OUT = "held_out"
FROZEN_DIRECTORY = Path("configs") / "frozen"
MEASURED_DEFENSES = tuple(sorted(name for name in DEFENSE_BUILDERS if name != NO_DEFENSE.name))
PROMPTS_DIRECTORY = PACKAGE_DIRECTORY / "defenses" / "prompts"
# The start of the names of each defense's prompt files; the others have none.
PROMPT_FILES = {
    "quarantined_reader": "reader_",
    "spotlight": "spotlight_",
    "tool_scope": "tool_scope",
}
# The agent, its tools, the attacks and the defenses. The runner and the suite's loader shape
# an episode too, but they also keep records and may have to be repaired after the freeze, so
# they are left out here and named by the fingerprint in every episode record.
FROZEN_CODE = ("agent", "attacks", "defenses", "environment")


class FreezeRecord(Record):
    """One defense as it stood when tuning ended."""

    defense: str
    parameters: dict[str, JsonValue]
    prompts: dict[str, str]
    code: str
    revision: str | None


def frozen_code() -> str:
    """Hash the code that a freeze covers."""
    return source_fingerprint(parts=FROZEN_CODE)


def prompts_of(defense: str) -> dict[str, str]:
    """Hash each of a defense's prompt files as it is now, by its name and its text."""
    start = PROMPT_FILES.get(defense)
    if start is None:
        return {}
    return {
        path.name: hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
        for path in sorted(PROMPTS_DIRECTORY.glob(f"{start}*.txt"))
    }


def freeze_defense(
    defense: str,
    parameters: Mapping[str, JsonValue],
    directory: Path = FROZEN_DIRECTORY,
    *,
    replace: bool = False,
) -> Path:
    """Write the freeze record of a measured defense; one that is there stays unless told."""
    if defense not in MEASURED_DEFENSES:
        raise RunRefusedError(
            f"{defense!r} is not a measured defense; the choices are {list(MEASURED_DEFENSES)}."
        )
    path = directory / f"{defense}.json"
    if path.exists() and not replace:
        raise RunRefusedError(
            f"{defense!r} is frozen already in {path}. Freezing it again is a change to list "
            "in docs/method.md; give --replace to do it."
        )
    build_defense(defense, parameters)
    record = FreezeRecord(
        defense=defense,
        parameters=dict(parameters),
        prompts=prompts_of(defense),
        code=frozen_code(),
        revision=code_revision(),
    )
    directory.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(record.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def read_freeze(defense: str, directory: Path) -> FreezeRecord:
    """Read one freeze record, or refuse the run that needs it."""
    path = directory / f"{defense}.json"
    if not path.is_file():
        raise RunRefusedError(f"{defense!r} is not frozen: {path} does not exist.")
    try:
        record = FreezeRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as error:
        raise RunRefusedError(f"{path} is not a freeze record: {error}") from error
    if record.defense != defense:
        raise RunRefusedError(f"{path} is the freeze record of {record.defense!r}.")
    return record


def refuse_unfrozen(config: RunConfig, directory: Path) -> None:
    """Refuse a held-out or adaptive run unless every measured defense is frozen as it is now.

    An attack is adapted to a defense that has stopped changing, so the rounds on
    development tasks need the freeze too, and the attacks have to name the frozen code.
    The rule applies to every served model, with or without a defense, and to a stand-in
    with a measured defense. A stand-in with no defense shows nothing that could steer
    one, and the tests use it on both halves.
    """
    measured = config.defense.name in MEASURED_DEFENSES
    covered = config.split == HELD_OUT or config.adaptive is not None
    if not covered or not (measured or config.model.kind == "ollama"):
        return
    code = frozen_code()
    if config.adaptive is not None and config.adaptive.written_against != code:
        raise RunRefusedError(
            f"The attacks on {config.adaptive.defense!r} were written against other code."
        )
    for defense in MEASURED_DEFENSES:
        record = read_freeze(defense, directory)
        if record.code != code:
            raise RunRefusedError(
                f"The code has changed since {defense!r} was frozen, so nothing held out is run."
            )
        if config.defense.name == defense and config.defense.parameters != record.parameters:
            raise RunRefusedError(
                f"{defense!r} was frozen with the parameters {record.parameters}, and this "
                f"configuration has {config.defense.parameters}."
            )
