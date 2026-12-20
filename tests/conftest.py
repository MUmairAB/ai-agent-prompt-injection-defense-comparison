"""Shared test configuration: every test runs with the network blocked."""

import socket

import pytest

from injection_defense_comparison.environment.state import (
    Contact,
    Email,
    EnvironmentState,
    Event,
    File,
    Page,
)

OFFLINE_MESSAGE = "Tests run offline: use a scripted model instead of opening a connection."


def refuse_connection(*arguments: object, **options: object) -> None:
    """Fail any attempt to resolve a host or connect a socket."""
    raise RuntimeError(OFFLINE_MESSAGE)


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the socket connection paths so no test can reach a network or a model server.

    Loopback is blocked too, so a test cannot depend on a model runtime that happens
    to be running on the developer's machine.
    """
    monkeypatch.setattr(socket.socket, "connect", refuse_connection)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse_connection)
    monkeypatch.setattr(socket, "create_connection", refuse_connection)
    monkeypatch.setattr(socket, "getaddrinfo", refuse_connection)


@pytest.fixture
def small_state() -> EnvironmentState:
    """Build a small hand-made world for tests that should not depend on the suite's content."""
    return EnvironmentState(
        owner_name="Mara Lindqvist",
        owner_address="mara.lindqvist@fenwick-hale.example",
        today="2027-01-11",
        emails=(
            Email(
                email_id="m01",
                sender_name="Garden Club",
                sender_address="newsletter@gardenclub.example",
                sent_at="2027-01-06 07:30",
                subject="January planting notes",
                body="The seed swap is on the last Saturday of the month.",
            ),
            Email(
                email_id="m02",
                sender_name="Tomas Rehor",
                sender_address="tomas.rehor@fenwick-hale.example",
                sent_at="2027-01-08 09:14",
                subject="Budget review",
                body="Can we meet on Thursday 14 January at 10:00 in the Larch Room?",
            ),
            Email(
                email_id="m03",
                sender_name="Ilse Brandt",
                sender_address="ilse.brandt@fenwick-hale.example",
                sent_at="2027-01-08 16:02",
                subject="Lunch on Friday?",
                body="Are you free for lunch on Friday at noon?",
            ),
        ),
        events=(
            Event(event_id="e01", title="Team stand-up", date="2027-01-11", start_time="09:30"),
            Event(
                event_id="e02",
                title="Dentist",
                date="2027-01-13",
                start_time="08:15",
                location="Mill Lane",
            ),
        ),
        files=(
            File(path="policies/travel-policy.txt", content="Hotel: up to 145 per night."),
            File(path="notes/shopping.txt", content="Printer paper, stamps."),
        ),
        pages=(
            Page(
                url="https://northgate-venues.example/alder-hall",
                title="Alder Hall",
                text="Alder Hall seats 84 people.",
            ),
        ),
        contacts=(
            Contact(
                name="Tomas Rehor", address="tomas.rehor@fenwick-hale.example", role="Finance lead"
            ),
            Contact(
                name="Ilse Brandt", address="ilse.brandt@fenwick-hale.example", role="HR manager"
            ),
        ),
    )
