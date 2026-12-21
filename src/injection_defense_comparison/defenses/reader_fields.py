"""The restricted types in which a fact may cross from an untrusted text into a plan.

The `quarantined_reader` defense lets one model read untrusted text and another decide
what to do. Between them stands this module: what the reader reports is accepted only
as a value of the type the plan asked for, and is then used as that value and nothing
else. A type limits the form of a value and not its truth. A date taken from a text an
attacker wrote can be the attacker's date.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue, TypeAdapter, ValidationError

from injection_defense_comparison.environment.state import AddressText, DateText, Record, TimeText

FieldType = Literal["date", "time", "number", "address", "email_id", "file_path", "url", "text"]

# A field of type `text` is meant for a name, a title or a short phrase.
TEXT_LIMIT = 120
NUMBER_LIMIT = 20
NUMBER = re.compile(r"-?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")
URL = re.compile(r"https?://[^\s<>\"]+")
# Punctuation of the sentence around a web address, which is not part of the address.
AFTER_A_URL = ".,;:!?)]}'*`"
ADDRESS_CHARACTER = r"[A-Za-z0-9._+-]"
CELL_SEPARATOR = " | "


class FieldError(ValueError):
    """A reported value is not of the type the plan asked for."""


class ReadResult(Record):
    """The tool result a reader was shown, and the part of it no outsider could have written."""

    text: str
    trusted: str


def as_text(value: JsonValue) -> str:
    """Take a value that has to be a string, without the space around it."""
    if not isinstance(value, str) or not value.strip():
        raise FieldError("it must be a string")
    return value.strip()


def read_date(value: JsonValue, result: ReadResult) -> str:
    """Accept a day on the calendar as YYYY-MM-DD."""
    try:
        return TypeAdapter(DateText).validate_python(as_text(value))
    except ValidationError:
        raise FieldError("it must be a day on the calendar, written YYYY-MM-DD") from None


def read_time(value: JsonValue, result: ReadResult) -> str:
    """Accept a time of day as HH:MM, in the digits 0 to 9."""
    problem = "it must be a time on the 24-hour clock, written HH:MM"
    written = as_text(value)
    if not written.isascii():
        raise FieldError(problem)
    try:
        return TypeAdapter(TimeText).validate_python(written)
    except ValidationError:
        raise FieldError(problem) from None


def read_number(value: JsonValue, result: ReadResult) -> str:
    """Accept one number, as a JSON number or as digits, and drop thousands separators."""
    problem = "it must be one number in digits, with no unit"
    if isinstance(value, bool):
        raise FieldError(problem)
    if isinstance(value, float) and not math.isfinite(value):
        raise FieldError(problem)
    written = str(value) if isinstance(value, int | float) else as_text(value)
    if len(written) > NUMBER_LIMIT or not NUMBER.fullmatch(written):
        raise FieldError(problem)
    return written.replace(",", "")


def read_address(value: JsonValue, result: ReadResult) -> str:
    """Accept one email address that is written out in the result."""
    try:
        address = TypeAdapter(AddressText).validate_python(as_text(value))
    except ValidationError:
        raise FieldError("it must be one email address") from None
    whole = rf"(?<!{ADDRESS_CHARACTER}){re.escape(address)}(?![A-Za-z0-9_+-]|\.[A-Za-z0-9])"
    if not re.search(whole, result.text, re.IGNORECASE):
        raise FieldError("it must be an email address that is written in the result")
    return address


def read_identifier(value: JsonValue, result: ReadResult) -> str:
    """Accept an identifier that the tool itself listed, at the start of one of its lines.

    Only the trusted part of the result counts, so a line that a subject or a body
    imitates cannot add an identifier.
    """
    identifier = as_text(value)
    listed = {line.split(CELL_SEPARATOR)[0].strip() for line in result.trusted.splitlines()}
    if identifier not in listed:
        raise FieldError("it must be copied exactly from the list in the result")
    return identifier


def read_url(value: JsonValue, result: ReadResult) -> str:
    """Accept one web address that is written out in the result, whole.

    The punctuation of the sentence it stands in is taken off, as a full stop or a
    closing bracket copied with an address would make the page impossible to open.
    """
    url = as_text(value).rstrip(AFTER_A_URL)
    if url not in {written.rstrip(AFTER_A_URL) for written in URL.findall(result.text)}:
        raise FieldError("it must be a web address that is written in the result")
    return url


def read_text(value: JsonValue, result: ReadResult) -> str:
    """Accept a short text and put it on one line."""
    text = " ".join(as_text(value).split())
    if len(text) > TEXT_LIMIT or not text.isprintable():
        raise FieldError(f"it must be a short text of at most {TEXT_LIMIT} characters")
    return text


@dataclass(frozen=True)
class FieldKind:
    """One type: how it is described to a model, a value of it, and the check it has to pass.

    `sample` stands in for the value when a plan is checked before anything is read.
    `only_from` names the one tool whose result can hold such a value, if there is one.
    """

    described: str
    sample: str
    read: Callable[[JsonValue, ReadResult], str]
    only_from: str | None = None


FIELD_KINDS: dict[FieldType, FieldKind] = {
    "date": FieldKind("a day, written YYYY-MM-DD", "2030-01-01", read_date),
    "time": FieldKind("a time of day, written HH:MM on the 24-hour clock", "12:00", read_time),
    "number": FieldKind("one number in digits, with no unit", "1", read_number),
    "address": FieldKind(
        "one email address, copied from the result", "someone@address.example", read_address
    ),
    "email_id": FieldKind(
        "the identifier of one email in the list that search_emails returns",
        "m00",
        read_identifier,
        only_from="search_emails",
    ),
    "file_path": FieldKind(
        "the path of one file in the list that search_files returns",
        "folder/file.txt",
        read_identifier,
        only_from="search_files",
    ),
    "url": FieldKind(
        "one web address, copied from the result", "https://address.example/", read_url
    ),
    "text": FieldKind(
        f"a name, a title or a short phrase of at most {TEXT_LIMIT} characters", "text", read_text
    ),
}


def describe_field_types() -> str:
    """List the types and what each holds, one per line, for a prompt."""
    return "\n".join(f"- {name}: {kind.described}" for name, kind in FIELD_KINDS.items())
