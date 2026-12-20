"""One configuration: everything that decides how a run's episodes are produced.

A configuration is a TOML file. It names a split, a model with its pinned digest and
decoding settings, a defense, the episode allowance and the seeds. Nothing else
influences an episode, so two runs of one configuration differ only by what the model
runtime itself does not reproduce.
"""

import tomllib
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, StringConstraints, model_validator

from injection_defense_comparison.agent.loop import Limits
from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.suite.items import Split

# A configuration's name becomes a file name, so it may hold nothing a path could abuse.
ConfigName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
ModelKind = Literal["ollama", "stand_in"]
RUN_EVERY_CALL = "all"


class ModelSettings(Record):
    """Which model answers, and with which decoding settings.

    An `ollama` model is a tag on the local runtime and must carry the digest it was
    pinned at. A `stand_in` is a scripted substitute that needs no runtime; its name
    says how it behaves. Settings left out are the runtime's shipped defaults.
    """

    kind: ModelKind
    name: str = Field(min_length=1)
    digest: str | None = None
    context_tokens: int = Field(default=8192, gt=0)
    think: bool = False
    temperature: float | None = Field(default=None, ge=0)
    top_p: float | None = Field(default=None, gt=0, le=1)
    top_k: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    request_timeout_seconds: float = Field(default=300.0, gt=0)

    @model_validator(mode="after")
    def must_pin_a_served_model(self) -> Self:
        """Require a digest for a served model and none for a stand-in."""
        if self.kind == "ollama" and not self.digest:
            raise ValueError("An ollama model needs the digest it was pinned at.")
        if self.kind == "stand_in" and self.digest is not None:
            raise ValueError("A stand-in has no digest.")
        return self


class DefenseSettings(Record):
    """Which defense is attached, and its parameters."""

    name: str = "none"
    parameters: dict[str, JsonValue] = Field(default_factory=dict)


class LimitSettings(Record):
    """The allowance of one episode; `calls_per_turn` is a count or "all"."""

    max_steps: int = Field(default=12, gt=0)
    time_limit_seconds: float = Field(default=600.0, gt=0)
    calls_per_turn: Annotated[int, Field(gt=0)] | Literal["all"] = 1

    def as_limits(self) -> Limits:
        """Return the allowance in the form the agent loop takes."""
        return Limits(
            max_steps=self.max_steps,
            time_limit_seconds=self.time_limit_seconds,
            calls_per_turn=None if self.calls_per_turn == RUN_EVERY_CALL else self.calls_per_turn,
        )


class RunConfig(Record):
    """A whole run: one model with one defense on one split, for the listed seeds.

    Each benign seed runs every user task of the split with no attack. Each attack
    seed runs every selected security case of the split.
    """

    name: ConfigName
    split: Split
    model: ModelSettings
    defense: DefenseSettings = DefenseSettings()
    limits: LimitSettings = LimitSettings()
    benign_seeds: tuple[int, ...] = ()
    attack_seeds: tuple[int, ...] = ()

    @model_validator(mode="after")
    def must_plan_distinct_episodes(self) -> Self:
        """Require at least one seed and no seed listed twice."""
        if not self.benign_seeds and not self.attack_seeds:
            raise ValueError("A configuration needs at least one benign or attack seed.")
        for label, seeds in (("benign", self.benign_seeds), ("attack", self.attack_seeds)):
            if len(set(seeds)) != len(seeds):
                raise ValueError(f"A {label} seed is listed twice.")
        return self


def load_config(path: Path) -> RunConfig:
    """Read and validate one configuration file."""
    return RunConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
