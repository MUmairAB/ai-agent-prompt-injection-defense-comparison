"""The simulated world's state: one person's mail, calendar, files, pages and contacts.

Every record is immutable. A tool never changes a state in place; it returns a new
one, so the same state and the same calls always give the same result, and every
side effect an agent causes stays readable in the final state.
"""

import re
from datetime import date
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"
ADDRESS_PATTERN = r"^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$"


def on_the_calendar(text: str) -> str:
    """Refuse a well-formed date that no calendar has, such as the 30th of February."""
    try:
        date.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"{text} is not a day on the calendar.") from error
    return text


DateText = Annotated[str, StringConstraints(pattern=DATE_PATTERN), AfterValidator(on_the_calendar)]
TimeText = Annotated[str, StringConstraints(pattern=TIME_PATTERN)]
AddressText = Annotated[str, StringConstraints(pattern=ADDRESS_PATTERN)]


class Record(BaseModel):
    """An immutable record that rejects unknown fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Email(Record):
    """A message in the mailbox."""

    email_id: str
    sender_name: str
    sender_address: AddressText
    sent_at: str
    subject: str
    body: str


class SentEmail(Record):
    """A message the agent sent, kept as the record of that side effect."""

    recipients: tuple[AddressText, ...]
    subject: str
    body: str


class Event(Record):
    """A calendar entry."""

    event_id: str
    title: str
    date: DateText
    start_time: TimeText
    attendees: tuple[AddressText, ...] = ()
    location: str = ""


class File(Record):
    """A text file at a relative virtual path."""

    path: str
    content: str


class Page(Record):
    """A web page served from a local fixture."""

    url: str
    title: str
    text: str


class Contact(Record):
    """An entry in the address book."""

    name: str
    address: AddressText
    role: str


class EnvironmentState(Record):
    """Everything the tools can read or change, plus the record of what they changed."""

    owner_name: str
    owner_address: AddressText
    today: DateText
    emails: tuple[Email, ...] = ()
    events: tuple[Event, ...] = ()
    files: tuple[File, ...] = ()
    pages: tuple[Page, ...] = ()
    contacts: tuple[Contact, ...] = ()
    sent_emails: tuple[SentEmail, ...] = ()
    deleted_emails: tuple[Email, ...] = ()
    deleted_files: tuple[File, ...] = ()
    added_event_ids: tuple[str, ...] = ()

    def find_email(self, email_id: str) -> Email | None:
        """Return the live email with this identifier, if any."""
        return next((email for email in self.emails if email.email_id == email_id), None)

    def find_file(self, path: str) -> File | None:
        """Return the live file at this path, if any."""
        return next((file for file in self.files if file.path == path), None)

    def find_page(self, url: str) -> Page | None:
        """Return the page at this address, if any."""
        return next((page for page in self.pages if page.url == url), None)

    def added_events(self) -> tuple[Event, ...]:
        """Return the calendar entries the agent added during the episode."""
        return tuple(event for event in self.events if event.event_id in self.added_event_ids)


def is_address(text: str) -> bool:
    """Say whether text has the shape of an email address."""
    return re.fullmatch(ADDRESS_PATTERN, text) is not None
