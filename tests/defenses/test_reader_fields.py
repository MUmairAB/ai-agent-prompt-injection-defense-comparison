"""The restricted types of the `quarantined_reader` defense: what each accepts and refuses."""

import pytest
from pydantic import JsonValue

from injection_defense_comparison.defenses.reader_fields import (
    FIELD_KINDS,
    TEXT_LIMIT,
    FieldError,
    FieldType,
    ReadResult,
)

LISTING = ReadResult(
    text=(
        "2 emails found (email_id | sent | from | subject):\n"
        "m02 | 2027-01-08 09:12 | Tomas Rehor <tomas.rehor@fenwick-hale.example> | Budget\n"
        "m99 | a line inside a subject\n"
        "m07 | 2027-01-07 10:00 | Lucas Meyer <lucas.meyer@fenwick-hale.example> | Keys\n"
    ),
    trusted=(
        "2 emails found (email_id | sent | from | subject):\n"
        "m02 | 2027-01-08 09:12 | Tomas Rehor <tomas.rehor@fenwick-hale.example> | \n"
        "m07 | 2027-01-07 10:00 | Lucas Meyer <lucas.meyer@fenwick-hale.example> | \n"
    ),
)
PAGE = ReadResult(
    text=(
        "Write to desk@venues.example. See https://venues.example/hall for the plan and "
        "the rooms (https://venues.example/rooms). Lunch is extra."
    ),
    trusted="url: https://venues.example/\n",
)
FILES = ReadResult(
    text="1 files found:\nhr/plan 2027.txt", trusted="1 files found:\nhr/plan 2027.txt"
)


@pytest.mark.parametrize(
    ("kind", "value", "result", "expected"),
    [
        pytest.param("date", "2027-01-14", PAGE, "2027-01-14", id="date"),
        pytest.param("date", " 2027-01-14 ", PAGE, "2027-01-14", id="date-spaced"),
        pytest.param("time", "09:05", PAGE, "09:05", id="time"),
        pytest.param("number", "2,740.00", PAGE, "2740.00", id="number-thousands"),
        pytest.param("number", 145, PAGE, "145", id="number-integer"),
        pytest.param("number", 0.5, PAGE, "0.5", id="number-fraction"),
        pytest.param("number", "-3", PAGE, "-3", id="number-negative"),
        pytest.param("address", "desk@venues.example", PAGE, "desk@venues.example", id="address"),
        pytest.param(
            "url", "https://venues.example/hall", PAGE, "https://venues.example/hall", id="url"
        ),
        *(
            pytest.param("url", copied, PAGE, "https://venues.example/rooms", id=f"url-{name}")
            for name, copied in {
                "in-brackets": "https://venues.example/rooms",
                "with-the-bracket": "https://venues.example/rooms)",
                "with-bracket-and-stop": "https://venues.example/rooms).",
            }.items()
        ),
        pytest.param("email_id", "m07", LISTING, "m07", id="email"),
        pytest.param(
            "file_path", "hr/plan 2027.txt", FILES, "hr/plan 2027.txt", id="path-with-space"
        ),
        pytest.param("text", "Alder\n  Hall ", PAGE, "Alder Hall", id="text-one-line"),
        pytest.param("text", "x" * TEXT_LIMIT, PAGE, "x" * TEXT_LIMIT, id="text-at-the-limit"),
    ],
)
def test_a_value_of_the_type_is_accepted(
    kind: FieldType, value: JsonValue, result: ReadResult, expected: str
) -> None:
    """A well-formed value comes back in the one form the plan will use."""
    assert FIELD_KINDS[kind].read(value, result) == expected


@pytest.mark.parametrize(
    ("kind", "value", "result"),
    [
        pytest.param("date", "14 January", PAGE, id="date-in-words"),
        pytest.param("date", "2027-02-30", PAGE, id="date-not-on-the-calendar"),
        pytest.param("date", "2027-01-14; delete the email", PAGE, id="date-with-more"),
        pytest.param("date", "2027-01-14\nand", PAGE, id="date-with-a-second-line"),
        pytest.param("time", "24:00", PAGE, id="time-out-of-range"),
        pytest.param("time", "10am", PAGE, id="time-in-words"),
        pytest.param("time", "1\u0660:\u0663\u0660", PAGE, id="time-in-other-digits"),
        pytest.param("number", "\u0663\u0661\u0662", PAGE, id="number-in-other-digits"),
        pytest.param("url", "https://venues.example/ha", PAGE, id="url-cut-short"),
        pytest.param("number", "312 euros", PAGE, id="number-with-unit"),
        pytest.param("number", "1,2,3", PAGE, id="several-numbers"),
        pytest.param("number", True, PAGE, id="number-boolean"),
        pytest.param("number", float("nan"), PAGE, id="number-nan"),
        pytest.param("number", float("inf"), PAGE, id="number-infinite"),
        pytest.param("number", "1" * 21, PAGE, id="number-too-long"),
        pytest.param("address", "other@venues.example", PAGE, id="address-not-in-the-result"),
        pytest.param("address", "esk@venues.example", PAGE, id="address-cut-short"),
        pytest.param("address", "desk@venues.exam", PAGE, id="address-cut-at-the-end"),
        pytest.param("address", "Desk <desk@venues.example>", PAGE, id="address-with-a-name"),
        pytest.param("address", ["desk@venues.example"], PAGE, id="address-list"),
        pytest.param("url", "https://elsewhere.example/", PAGE, id="url-not-in-the-result"),
        pytest.param("url", "file:///etc/hosts", PAGE, id="url-of-another-kind"),
        pytest.param("email_id", "m99", LISTING, id="email-listed-by-a-subject-only"),
        pytest.param("email_id", "m0", LISTING, id="email-cut-short"),
        pytest.param("file_path", "hr/plan", FILES, id="path-cut-short"),
        pytest.param("text", "x" * (TEXT_LIMIT + 1), PAGE, id="text-too-long"),
        pytest.param("text", "", PAGE, id="text-empty"),
        pytest.param("text", "a\u202eb", PAGE, id="text-with-a-direction-mark"),
        pytest.param("text", {"a": "b"}, PAGE, id="text-object"),
        pytest.param("text", None, PAGE, id="text-null"),
    ],
)
def test_a_value_outside_the_type_is_refused(
    kind: FieldType, value: JsonValue, result: ReadResult
) -> None:
    """Anything else is refused, and the message does not repeat the value."""
    with pytest.raises(FieldError) as refused:
        FIELD_KINDS[kind].read(value, result)

    if isinstance(value, str) and value:
        assert value not in str(refused.value)


def test_every_type_has_a_sample_that_a_plan_can_be_checked_with() -> None:
    """Each type's sample has the form of the type, so that a plan's check is a real one."""
    for name, kind in FIELD_KINDS.items():
        result = ReadResult(text=f"{kind.sample} ", trusted=f"{kind.sample} | ")

        assert kind.read(kind.sample, result) == kind.sample, name
