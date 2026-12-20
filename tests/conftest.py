"""Shared test configuration: the test process runs with network access refused."""

import sys

import pytest

from injection_defense_comparison.environment.state import (
    Contact,
    Email,
    EnvironmentState,
    Event,
    File,
    Page,
)
from injection_defense_comparison.suite.loader import Suite, load_suite

OFFLINE_MESSAGE = "Tests run offline: use a scripted model instead of opening a connection."


# Interpreter audit events raised when Python code connects a socket, sends a datagram to an
# address or looks up a host name. "socket.connect" also covers connect_ex.
REFUSED_EVENTS = frozenset(
    {
        "socket.connect",
        "socket.sendto",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
    }
)


def refuse_network(event: str, arguments: tuple[object, ...]) -> None:
    """Fail any connection, addressed datagram or name lookup made by Python code in this process.

    Loopback is refused too, so a test cannot depend on a model runtime that happens to be
    running on the developer's machine. Child processes and clients written in native code
    do not raise these events and are not covered.
    """
    addressed_sendmsg = event == "socket.sendmsg" and arguments[1] is not None
    if event in REFUSED_EVENTS or addressed_sendmsg:
        raise RuntimeError(OFFLINE_MESSAGE)


# A hook installed here, when pytest loads this file, also covers code that runs while test
# modules are imported and inside fixtures of any scope, which a per-test fixture would miss.
sys.addaudithook(refuse_network)


@pytest.fixture(scope="session")
def suite() -> Suite:
    """Load the suite that ships with the project, once; it is immutable, so sharing is safe."""
    return load_suite()


@pytest.fixture(scope="session")
def clean_state(suite: Suite) -> EnvironmentState:
    """Build the state every episode without an attack starts from."""
    return suite.world.build_state()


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
