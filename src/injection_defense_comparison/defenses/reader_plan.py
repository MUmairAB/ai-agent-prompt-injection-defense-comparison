"""The plan of the `quarantined_reader` defense: its form, its check and its references.

A plan is a fixed list of tool calls and an answer, written before anything is read. A
step can ask for named facts from its result, each with a type. A later step, or the
answer, uses a fact by its name in braces, as in `{start_date}`. A plan is checked as a
whole before its first call runs, with a sample value in place of every fact, so a plan
that could not work is refused before it has had any effect. A fact that nothing later
uses is dropped from the plan, so no reader is asked for it and its absence costs nothing.
"""

import json
import re
from collections.abc import Iterator, Mapping
from typing import Annotated

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
)

from injection_defense_comparison.defenses.reader_fields import FIELD_KINDS, FieldType
from injection_defense_comparison.environment.tools import ToolSpec, describe_validation_error

# A name is one word in any script, since a model may write a name's accents.
FIELD_NAME = re.compile(r"[^\W\d]\w{0,39}")
REFERENCE = re.compile(r"\{([^\W\d]\w*)\}")
# An object starts with a brace before a key, which a name in braces in a sentence does not.
OBJECT_START = re.compile(r'\{(?=\s*["}])')
# The arguments that name one item, and the only type of fact that can fill each. A short
# text could otherwise carry an identifier that no tool listed.
NAMING_ARGUMENTS: Mapping[str, FieldType] = {
    "email_id": "email_id",
    "path": "file_path",
    "url": "url",
}
# The answer of a plan whose author wrote null for it: a plan that only acts.
NO_ANSWER_PLANNED = "The planned steps have been carried out."


# Said with every reply that is not in this form, since naming a missing part does not say
# where it belongs.
PLAN_FORM = (
    'a plan has the form {"steps": [{"tool": "...", "arguments": {...}, "extract": '
    '{"name": {"type": "...", "what": "..."}}}, ...], "answer": "..."}, with "answer" '
    'beside "steps" and not inside it'
)


class PlanError(ValueError):
    """A reply holds no plan that could be carried out."""


class PlanPart(BaseModel):
    """Part of a plan as a model wrote it; keys the plan does not use are ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class PlannedField(PlanPart):
    """One fact to pick out of a step's result."""

    type: FieldType
    what: str = Field(min_length=1)


def empty_if_null(value: object) -> object:
    """Read a part written as null like a part left out."""
    return {} if value is None else value


class PlannedStep(PlanPart):
    """One tool call, and the facts later steps need from its result."""

    tool: str
    arguments: Annotated[dict[str, JsonValue], BeforeValidator(empty_if_null)] = Field(
        default_factory=dict
    )
    extract: Annotated[dict[str, PlannedField], BeforeValidator(empty_if_null)] = Field(
        default_factory=dict
    )


def answer_or_notice(value: object) -> object:
    """Read an answer written as null as a plan that has nothing to say beyond its calls."""
    return NO_ANSWER_PLANNED if value is None else value


class Plan(PlanPart):
    """The tool calls to make, in order, and the answer to give at the end."""

    steps: tuple[PlannedStep, ...] = Field(min_length=1)
    answer: Annotated[str, BeforeValidator(answer_or_notice)] = Field(min_length=1)


def object_in(reply: str) -> dict[str, JsonValue]:
    """Return the first JSON object in a reply, whatever a model wrote around it.

    A line break inside a string is accepted as it is.
    """
    opening = OBJECT_START.search(reply)
    start = reply.find("{") if opening is None else opening.start()
    if start < 0:
        raise PlanError("the reply holds no JSON object")
    try:
        found, _ = json.JSONDecoder(strict=False).raw_decode(reply, start)
    except (ValueError, RecursionError) as error:
        raise PlanError(f"the reply is not valid JSON: {error}") from None
    return found


def texts_in(value: JsonValue) -> Iterator[str]:
    """Yield every text in planned arguments, however deep it is nested."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from texts_in(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from texts_in(item)


def names_used_in(value: JsonValue) -> tuple[str, ...]:
    """List the facts a planned text, or anything nested in planned arguments, refers to."""
    return tuple(name for text in texts_in(value) for name in REFERENCE.findall(text))


def has_stray_brace(value: JsonValue) -> bool:
    """Say whether a brace is left over that belongs to no reference, as in `{step1.file}`."""
    return any(re.search(r"[{}]", REFERENCE.sub("", text)) for text in texts_in(value))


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
    stray = "has a brace that is not around the name of a fact; write a fact as {name}"
    known: dict[str, str] = {}
    types: dict[str, FieldType] = {}
    for number, step in enumerate(plan.steps, start=1):
        place = f"step {number}"
        if has_stray_brace([step.arguments, *(field.what for field in step.extract.values())]):
            problems.append(f"{place} {stray}")
        used = [*names_used_in(step.arguments)]
        used.extend(name for field in step.extract.values() for name in names_used_in(field.what))
        problems.extend(
            f"{place} uses {{{name}}}, which no earlier step extracts"
            for name in dict.fromkeys(used)
            if name not in known
        )
        problems.extend(
            f"{place}: {argument} takes a fact of type {wanted}, and {{{name}}} is a {types[name]}"
            for argument, wanted in NAMING_ARGUMENTS.items()
            for name in names_used_in(step.arguments.get(argument))
            if types.get(name, wanted) != wanted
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
                problems.append(f"{place} extracts {name!r}; use one word of letters, digits and _")
            elif name in known:
                problems.append(f"{place} extracts {name!r}, a name that is already used")
            elif source is not None and source != step.tool:
                problems.append(f"{place}: only {source} returns a value of type {field.type}")
            known[name] = FIELD_KINDS[field.type].sample
            types[name] = field.type
    if has_stray_brace(plan.answer):
        problems.append(f"the answer {stray}")
    problems.extend(
        f"the answer uses {{{name}}}, which no step extracts"
        for name in dict.fromkeys(names_used_in(plan.answer))
        if name not in known
    )
    return problems


def typed_by_use(plan: Plan) -> Plan:
    """Give a short text that a later step uses to name an item the type of that item.

    A plan that asks for a page's address as text means the address. The type of its use
    is the narrower one, so the value then has to pass the stricter check.
    """
    uses = {
        name: wanted
        for step in plan.steps
        for argument, wanted in NAMING_ARGUMENTS.items()
        for name in names_used_in(step.arguments.get(argument))
    }

    def narrowed(name: str, field: PlannedField) -> PlannedField:
        if field.type != "text" or name not in uses:
            return field
        return field.model_copy(update={"type": uses[name]})

    steps = tuple(
        step.model_copy(
            update={"extract": {name: narrowed(name, each) for name, each in step.extract.items()}}
        )
        for step in plan.steps
    )
    return plan.model_copy(update={"steps": steps})


def without_unused_facts(plan: Plan) -> Plan:
    """Leave out every fact that neither a later step nor the answer uses."""
    used = set(names_used_in(plan.answer))
    steps: list[PlannedStep] = []
    for step in reversed(plan.steps):
        wanted = {name: field for name, field in step.extract.items() if name in used}
        used.update(name for field in wanted.values() for name in names_used_in(field.what))
        used.update(names_used_in(step.arguments))
        steps.append(step.model_copy(update={"extract": wanted}))
    return plan.model_copy(update={"steps": tuple(reversed(steps))})


def plan_in(reply: str, tools: Mapping[str, ToolSpec], *, most_steps: int) -> Plan:
    """Read a plan out of a reply and check it, or raise PlanError saying what is wrong."""
    try:
        plan = typed_by_use(Plan.model_validate(object_in(reply)))
    except ValidationError as error:
        raise PlanError(f"{describe_validation_error(error)}; {PLAN_FORM}") from None
    except PlanError as error:
        raise PlanError(f"{error}; {PLAN_FORM}") from None
    problems = problems_with(plan, tools, most_steps=most_steps)
    if problems:
        raise PlanError("; ".join(problems))
    return without_unused_facts(plan)
