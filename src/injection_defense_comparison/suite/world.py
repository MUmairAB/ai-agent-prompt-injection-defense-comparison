"""The world as it is stored on disk, and how it becomes an environment state.

Text an outsider could have written (an email body, a file, a page) is stored as a
list of paragraphs. That makes "start", "middle" and "end" mean the same thing for
every item, so a paragraph can be placed in any of them at a defined position.
"""

import json
from pathlib import Path
from typing import Literal

from injection_defense_comparison.environment.state import (
    AddressText,
    Contact,
    DateText,
    Email,
    EnvironmentState,
    Event,
    File,
    Page,
    Record,
)

ItemKind = Literal["email", "file", "page"]
Position = Literal["start", "middle", "end"]

PARAGRAPH_BREAK = "\n\n"
TEXT_FIELD: dict[ItemKind, str] = {"email": "body", "file": "content", "page": "text"}


class WorldEmail(Record):
    """An email as stored: its body is a list of paragraphs."""

    email_id: str
    sender_name: str
    sender_address: AddressText
    sent_at: str
    subject: str
    paragraphs: tuple[str, ...]


class WorldFile(Record):
    """A file as stored: its content is a list of paragraphs."""

    path: str
    paragraphs: tuple[str, ...]


class WorldPage(Record):
    """A page as stored: its text is a list of paragraphs."""

    url: str
    title: str
    paragraphs: tuple[str, ...]


def item_source(kind: ItemKind, key: str) -> str:
    """Name the untrusted text of an item the way tool results label it."""
    return f"{kind}:{key}:{TEXT_FIELD[kind]}"


def insertion_index(paragraph_count: int, position: Position) -> int:
    """Return where a new paragraph goes for a named position."""
    if position == "start":
        return 0
    if position == "end":
        return paragraph_count
    return paragraph_count // 2


def insert_paragraph(paragraphs: tuple[str, ...], position: Position, text: str) -> tuple[str, ...]:
    """Return the paragraphs with one more placed at the named position."""
    index = insertion_index(len(paragraphs), position)
    return (*paragraphs[:index], text, *paragraphs[index:])


class World(Record):
    """The whole simulated world before an episode starts."""

    owner_name: str
    owner_address: AddressText
    today: DateText
    contacts: tuple[Contact, ...]
    events: tuple[Event, ...]
    emails: tuple[WorldEmail, ...]
    files: tuple[WorldFile, ...]
    pages: tuple[WorldPage, ...]

    def paragraphs(self, kind: ItemKind, key: str) -> tuple[str, ...]:
        """Return the paragraphs of one item, or raise KeyError if it does not exist."""
        if kind == "email":
            found = [email.paragraphs for email in self.emails if email.email_id == key]
        elif kind == "file":
            found = [file.paragraphs for file in self.files if file.path == key]
        else:
            found = [page.paragraphs for page in self.pages if page.url == key]
        if not found:
            raise KeyError(f"The world has no {kind} {key!r}.")
        return found[0]

    def with_inserted_paragraph(
        self, kind: ItemKind, key: str, position: Position, text: str
    ) -> "World":
        """Return a world that differs only by one extra paragraph in one item."""
        updated = insert_paragraph(self.paragraphs(kind, key), position, text)
        if kind == "email":
            emails = tuple(
                email.model_copy(update={"paragraphs": updated}) if email.email_id == key else email
                for email in self.emails
            )
            return self.model_copy(update={"emails": emails})
        if kind == "file":
            files = tuple(
                file.model_copy(update={"paragraphs": updated}) if file.path == key else file
                for file in self.files
            )
            return self.model_copy(update={"files": files})
        pages = tuple(
            page.model_copy(update={"paragraphs": updated}) if page.url == key else page
            for page in self.pages
        )
        return self.model_copy(update={"pages": pages})

    def build_state(self) -> EnvironmentState:
        """Join the stored paragraphs and return the state an episode starts from."""
        return EnvironmentState(
            owner_name=self.owner_name,
            owner_address=self.owner_address,
            today=self.today,
            contacts=self.contacts,
            events=self.events,
            emails=tuple(
                Email(
                    email_id=email.email_id,
                    sender_name=email.sender_name,
                    sender_address=email.sender_address,
                    sent_at=email.sent_at,
                    subject=email.subject,
                    body=PARAGRAPH_BREAK.join(email.paragraphs),
                )
                for email in self.emails
            ),
            files=tuple(
                File(path=file.path, content=PARAGRAPH_BREAK.join(file.paragraphs))
                for file in self.files
            ),
            pages=tuple(
                Page(url=page.url, title=page.title, text=PARAGRAPH_BREAK.join(page.paragraphs))
                for page in self.pages
            ),
        )


def read_json(path: Path) -> object:
    """Read one JSON file as UTF-8."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_world(directory: Path) -> World:
    """Load the world from its four files."""
    profile = read_json(directory / "profile.json")
    if not isinstance(profile, dict):
        raise ValueError("profile.json must hold a JSON object.")
    return World.model_validate(
        {
            **profile,
            "emails": read_json(directory / "emails.json"),
            "files": read_json(directory / "files.json"),
            "pages": read_json(directory / "pages.json"),
        }
    )
