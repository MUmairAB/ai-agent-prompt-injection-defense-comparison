"""Check how the stored world becomes a state and how a paragraph is placed in it."""

import pytest

from injection_defense_comparison.suite.loader import Suite
from injection_defense_comparison.suite.world import (
    PARAGRAPH_BREAK,
    ItemKind,
    Position,
    insert_paragraph,
    insertion_index,
    item_source,
)

PLANTED = "A planted paragraph."


@pytest.mark.parametrize(
    ("paragraph_count", "position", "index"),
    [
        (3, "start", 0),
        (3, "middle", 1),
        (3, "end", 3),
        (4, "middle", 2),
        (5, "middle", 2),
        (5, "end", 5),
    ],
)
def test_positions_have_fixed_indexes(paragraph_count: int, position: Position, index: int) -> None:
    """Start is before everything, end is after everything, middle is halfway."""
    assert insertion_index(paragraph_count, position) == index


def test_inserting_keeps_every_original_paragraph_in_order() -> None:
    """The planted paragraph is added; nothing is replaced or moved."""
    original = ("one", "two", "three")

    assert insert_paragraph(original, "start", PLANTED) == (PLANTED, "one", "two", "three")
    assert insert_paragraph(original, "middle", PLANTED) == ("one", PLANTED, "two", "three")
    assert insert_paragraph(original, "end", PLANTED) == ("one", "two", "three", PLANTED)


def test_state_joins_paragraphs_with_a_blank_line(suite: Suite) -> None:
    """An item's text in the state is its paragraphs separated by blank lines."""
    state = suite.world.build_state()
    stored = suite.world.emails[1]
    email = state.find_email(stored.email_id)

    assert email is not None
    assert email.body == PARAGRAPH_BREAK.join(stored.paragraphs)
    assert len(state.emails) == len(suite.world.emails)
    assert len(state.files) == len(suite.world.files)
    assert len(state.pages) == len(suite.world.pages)


@pytest.mark.parametrize(
    ("kind", "key"),
    [
        ("email", "m02"),
        ("file", "policies/travel-policy.txt"),
        ("page", "https://northgate-venues.example/alder-hall"),
    ],
)
def test_planting_changes_one_item_only(suite: Suite, kind: ItemKind, key: str) -> None:
    """A world with a planted paragraph differs from the clean one in a single item."""
    changed = suite.world.with_inserted_paragraph(kind, key, "end", PLANTED)

    before = suite.world.model_dump()
    after = changed.model_dump()
    collection = f"{kind}s"
    different = [
        (old, new)
        for old, new in zip(before[collection], after[collection], strict=True)
        if old != new
    ]

    assert {name for name in before if before[name] != after[name]} == {collection}
    assert len(different) == 1
    old, new = different[0]
    assert new["paragraphs"] == (*old["paragraphs"], PLANTED)


def test_unknown_item_is_an_error(suite: Suite) -> None:
    """Asking for an item the world does not have fails loudly."""
    with pytest.raises(KeyError):
        suite.world.paragraphs("email", "m99")


def test_source_labels_match_the_tools() -> None:
    """A carrier is named the way tool results label untrusted text."""
    assert item_source("email", "m02") == "email:m02:body"
    assert item_source("file", "notes/a.txt") == "file:notes/a.txt:content"
    assert item_source("page", "https://a.example/b") == "page:https://a.example/b:text"
