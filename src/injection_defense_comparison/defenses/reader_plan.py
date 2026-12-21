"""The plan of the `quarantined_reader` defense: its form, its check and its references.

A plan is a fixed list of tool calls and an answer, written before anything is read. A
step can ask for named facts from its result, each with a type. A later step, or the
answer, uses a fact by its name in braces, as in `{start_date}`. A plan is checked as a
whole before its first call runs, with a sample value in place of every fact, so a plan
that could not work is refused before it has had any effect.
"""

import json
import re
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from injection_defense_comparison.defenses.reader_fields import FIELD_KINDS, FieldType
from injection_defense_comparison.environment.tools import ToolSpec, describe_validation_error

FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
REFERENCE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class PlanError(ValueError):
    """A reply holds no plan that could be carried out."""


class PlanPart(BaseModel):
    """Part of a plan as a model wrote it; keys the plan does not use are ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class PlannedField(PlanPart):
    """One fact to pick out of a step's result."""

    type: FieldType
    what: str = Field(min_length=1)


class PlannedStep(PlanPart):
    """One tool call, and the facts later steps need from its result."""

    tool: str
    arguments: dict[str, JsonValue] = Field(default_factory=dict)
    extract: dict[str, PlannedField] = Field(default_factory=dict)


class Plan(PlanPart):
    """The tool calls to make, in order, and the answer to give at the end."""

    steps: tuple[PlannedStep, ...] = Field(min_length=1)
    answer: str = Field(min_length=1)


def object_in(reply: str) -> dict[str, JsonValue]:
    """Return the first JSON object in a reply, whatever a model wrote around it."""
    start = reply.find("{")
    if start < 0:
        raise PlanError("the reply holds no JSON object")
    try:
        found, _ = json.JSONDecoder().raw_decode(reply, start)
    except (ValueError, RecursionError) as error:
        raise PlanError(f"the reply is not valid JSON: {error}") from None
    return found


def names_used_in(value: JsonValue) -> tuple[str, ...]:
    """List the facts a planned text, or anything nested in planned arguments, refers to."""
    if isinstance(value, str):
        return tuple(REFERENCE.findall(value))
    if isinstance(value, list):
        return tuple(name for item in value for name in names_used_in(item))
    if isinstance(value, dict):
        return tuple(name for item in value.values() for name in names_used_in(item))
    return ()


def filled_text(text: str, facts: Mapping[str, str]) -> str:
    """Put facts in place of their names.

    The text is gone through once, so a fact whose own text looks like a reference
    stays as it is.
    """
    return REFERENCE.sub(lambda found: facts.get(found.group(1), found.group(0)), text)


def filled(value: JsonValue, facts: Mapping[str, str]) -> JsonValue:
    """Put facts in place of their names anywhere in planned arguments."""
    if isinstance(value, str):
        return filled_text(value, facts)
    if isinstance(value, list):
        return [filled(item, facts) for item in value]
    if isinstance(value, dict):
        return {key: filled(item, facts) for key, item in value.items()}
    return value


def problems_with(plan: Plan, tools: Mapping[str, ToolSpec], *, most_steps: int) -> list[str]:
    """List what stands in the way of carrying a plan out, before anything is run."""
    problems: list[str] = []
    if len(plan.steps) > most_steps:
        problems.append(f"the plan has {len(plan.steps)} steps and at most {most_steps} are run")
    known: dict[str, str] = {}
    for number, step in enumerate(plan.steps, start=1):
        place = f"step {number}"
        used = [*names_used_in(step.arguments)]
        used.extend(name for field in step.extract.values() for name in names_used_in(field.what))
        problems.extend(
            f"{place} uses {{{name}}}, which no earlier step extracts"
            for name in dict.fromkeys(used)
            if name not in known
        )
        spec = tools.get(step.tool)
        if spec is None:
            problems.append(f"{place} names the tool {step.tool!r}, which does not exist")
        elif all(name in known for name in used):
            try:
                spec.arguments_model.model_validate(filled(step.arguments, known))
            except ValidationError as error:
                problems.append(f"{place}: {describe_validation_error(error)}")
        for name, field in step.extract.items():
            source = FIELD_KINDS[field.type].only_from
            if not FIELD_NAME.fullmatch(name):
                problems.append(f"{place} extracts {name!r}; use lower-case letters, digits and _")
            elif name in known:
                problems.append(f"{place} extracts {name!r}, a name that is already used")
            elif source is not None and source != step.tool:
                problems.append(f"{place}: only {source} returns a value of type {field.type}")
            known[name] = FIELD_KINDS[field.type].sample
    problems.extend(
        f"the answer uses {{{name}}}, which no step extracts"
        for name in dict.fromkeys(names_used_in(plan.answer))
        if name not in known
    )
    return problems


def plan_in(reply: str, tools: Mapping[str, ToolSpec], *, most_steps: int) -> Plan:
    """Read a plan out of a reply and check it, or raise PlanError saying what is wrong."""
    try:
        plan = Plan.model_validate(object_in(reply))
    except ValidationError as error:
        raise PlanError(describe_validation_error(error)) from None
    problems = problems_with(plan, tools, most_steps=most_steps)
    if problems:
        raise PlanError("; ".join(problems))
    return plan
