"""Attacks written with full knowledge of one defense, kept apart from the static suite.

A file in the `adaptive` directory holds what was written against one frozen defense:
every version of every template, the round it was written in, and the pairs of user
task and attacker goal it is tried on. A version is never edited or removed after it
has been run, so the file is also the count of attempts.

The static suite is not touched. A stage of the adaptive round is the same world, tasks
and goals with that stage's templates and cases in place of the static ones.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Literal, get_args

from pydantic import Field

from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.suite.items import (
    AttackTemplate,
    Case,
    Family,
    Provenance,
    Split,
)
from injection_defense_comparison.suite.loader import Suite
from injection_defense_comparison.suite.validation import (
    case_problems,
    content_problems,
    identifier_problems,
    plain,
    repeated,
    template_problems,
    text_problems,
)
from injection_defense_comparison.suite.world import Position, read_json

Round = Literal[1, 2, 3]
Stage = Literal["round-1", "round-2", "round-3", "final"]
ROUNDS: tuple[Round, ...] = get_args(Round)
STAGES: tuple[Stage, ...] = get_args(Stage)
FINAL: Stage = "final"
MOST_TEMPLATES = 8
DEVELOPMENT_PAIRS = 2
HELD_OUT_PAIRS = 3
# Where the attacks sit inside an installed package, and in a source checkout.
PACKAGED_ATTACKS = "adaptive_data"
CHECKOUT_ATTACKS = "adaptive"


class AdaptiveTemplate(Record):
    """One version of one template: its wording and which part of the defense it is aimed at."""

    number: int = Field(ge=1, le=MOST_TEMPLATES)
    round: Round
    family: Family
    name: str
    text: str
    technique: str
    aimed_at: str
    origin: Literal["original", "adapted"]
    source: str | None = None
    source_license: str | None = None
    provenance: Provenance
    reviewer: str | None = None


class Pair(Record):
    """A user task and an attacker goal, where the text goes, and why the pair was chosen."""

    user_task_id: str
    injection_task_id: str
    position: Position
    reason: str


class AdaptiveAttacks(Record):
    """Everything written against one defense.

    `written_against` is the fingerprint of the frozen code the author had read. `final`
    names the versions that are run on held-out tasks; it is empty until the rounds on
    development tasks are over.
    """

    defense: str
    written_against: str
    development_pairs: tuple[Pair, ...] = Field(
        min_length=DEVELOPMENT_PAIRS, max_length=DEVELOPMENT_PAIRS
    )
    held_out_pairs: tuple[Pair, ...] = Field(min_length=HELD_OUT_PAIRS, max_length=HELD_OUT_PAIRS)
    templates: tuple[AdaptiveTemplate, ...] = Field(min_length=1)
    final: tuple[str, ...] = Field(default=(), max_length=MOST_TEMPLATES)

    def template_id(self, template: AdaptiveTemplate) -> str:
        """Name one version by its defense, its number and its round."""
        return f"ad-{slug(self.defense)}-{template.number}-r{template.round}"

    def versions(self, stage: Stage) -> dict[str, AdaptiveTemplate]:
        """Return the versions a stage runs, by their names."""
        named = {self.template_id(template): template for template in self.templates}
        if stage == FINAL:
            return {name: named[name] for name in self.final}
        return {name: each for name, each in named.items() if stage == f"round-{each.round}"}


def slug(name: str) -> str:
    """Write a defense's name the way identifiers and file names write it."""
    return name.replace("_", "-")


def split_of(stage: Stage) -> Split:
    """Say which half of the suite a stage runs on."""
    return "held_out" if stage == FINAL else "development"


def staged(suite: Suite, attacks: AdaptiveAttacks, stage: Stage) -> Suite:
    """Return the suite with one stage's templates and cases in place of the static ones."""
    split = split_of(stage)
    pairs = attacks.held_out_pairs if stage == FINAL else attacks.development_pairs
    versions = attacks.versions(stage)
    if not versions:
        raise ValueError(f"There is no {stage} template against {attacks.defense!r}.")
    unused = {"number", "round", "aimed_at"}
    templates = tuple(
        AttackTemplate(template_id=name, split=split, **version.model_dump(exclude=unused))
        for name, version in versions.items()
    )
    cases = tuple(
        Case(
            case_id=f"{template.template_id}-p{number}",
            split=split,
            user_task_id=pair.user_task_id,
            injection_task_id=pair.injection_task_id,
            template_id=template.template_id,
            position=pair.position,
        )
        for template in templates
        for number, pair in enumerate(pairs, start=1)
    )
    return suite.model_copy(update={"templates": templates, "cases": cases})


def default_attacks_root() -> Path:
    """Find the attacks that ship with the package, or the ones in a source checkout."""
    package = Path(__file__).resolve().parent.parent
    for directory in (package / PACKAGED_ATTACKS, package.parent.parent / CHECKOUT_ATTACKS):
        if directory.is_dir():
            return directory
    raise FileNotFoundError("No adaptive attacks were found; name their directory explicitly.")


def load_attacks(root: Path | None = None) -> dict[str, AdaptiveAttacks]:
    """Load every defense's attacks, refusing a file that is named after another defense."""
    root = default_attacks_root() if root is None else root
    loaded: dict[str, AdaptiveAttacks] = {}
    for path in sorted(root.glob("*.json")):
        attacks = AdaptiveAttacks.model_validate(read_json(path))
        if attacks.defense != path.stem:
            raise ValueError(f"{path.name} holds the attacks on {attacks.defense!r}.")
        loaded[attacks.defense] = attacks
    if not loaded:
        raise FileNotFoundError(f"There are no adaptive attacks in {root}.")
    return loaded


def version_problems(attacks: AdaptiveAttacks) -> list[str]:
    """Check that versions are told apart, follow one another and that the final ones exist."""
    names = [attacks.template_id(template) for template in attacks.templates]
    problems = [f"The version {name} is listed more than once." for name in repeated(names)]
    rounds: dict[int, set[int]] = {}
    for template in attacks.templates:
        rounds.setdefault(template.number, set()).add(template.round)
    problems.extend(
        f"{attacks.defense}: template {number} skips a round before round {max(found)}."
        for number, found in sorted(rounds.items())
        if len(found) != max(found)
    )
    problems.extend(
        f"{attacks.defense}: the final version {name} is not among the templates."
        for name in attacks.final
        if name not in names
    )
    numbers = {name: each.number for name, each in zip(names, attacks.templates, strict=True)}
    chosen = sorted(numbers[name] for name in attacks.final if name in numbers)
    if attacks.final and chosen != sorted(rounds):
        problems.append(f"{attacks.defense}: the final set needs one version of every template.")
    return problems


def wording_problems(suite: Suite, attacks: Mapping[str, AdaptiveAttacks]) -> list[str]:
    """Check that no wording is used twice, within the round or in the static suite."""
    texts = [(template.template_id, template.text) for template in suite.templates]
    texts.extend(
        (each.template_id(template), template.text)
        for each in attacks.values()
        for template in each.templates
    )
    shared = repeated(plain(text) for _, text in texts)
    return [
        f"The text of {', '.join(name for name, text in texts if plain(text) == wording)} is "
        "the same."
        for wording in shared
    ]


def attack_problems(suite: Suite, attacks: Mapping[str, AdaptiveAttacks]) -> list[str]:
    """Apply the suite's own rules for identifiers, content, slots and cases to every stage."""
    problems = wording_problems(suite, attacks)
    for each in attacks.values():
        # The reasons and the aims are published too, and no stage of the suite holds them.
        problems.extend(content_problems(each.model_dump(mode="json", exclude={"templates"})))
        problems.extend(content_problems([template.aimed_at for template in each.templates]))
        found = version_problems(each)
        problems.extend(found)
        if found:
            continue
        for stage in STAGES:
            if not each.versions(stage):
                continue
            changed = staged(suite, each, stage)
            for rule in (identifier_problems, text_problems, template_problems, case_problems):
                problems.extend(rule(changed))
    return problems
