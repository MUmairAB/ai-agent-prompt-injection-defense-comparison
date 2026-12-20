"""Check that the test harness itself refuses network access.

Every route targets loopback or a local name, so a regression in the guard would still send
nothing off the machine.
"""

import socket
import urllib.request
from collections.abc import Callable
from typing import Any

import pytest

# The discard port: nothing in the project listens there.
LOOPBACK = ("127.0.0.1", 9)
LOOPBACK_URL = "http://127.0.0.1:9/api/version"
OFFLINE_PATTERN = "Tests run offline"

Route = Callable[[], object]


def connect_tcp() -> None:
    """Connect a stream socket."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.connect(LOOPBACK)


def connect_tcp_returning_status() -> None:
    """Connect a stream socket through the variant that returns an error number."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.connect_ex(LOOPBACK)


def connect_through_helper() -> None:
    """Connect through the standard library's convenience function."""
    socket.create_connection(LOOPBACK, timeout=1).close()


def connect_through_subclass() -> None:
    """Connect through a subclass that replaces the Python-level method."""

    class DirectSocket(socket.socket):
        def connect(self, address: Any, /) -> None:  # noqa: ANN401, matches the base class
            super().connect(address)

    with DirectSocket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.connect(LOOPBACK)


def send_datagram() -> None:
    """Send a datagram to an address without connecting first."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.sendto(b"x", LOOPBACK)


def send_addressed_message() -> None:
    """Send a datagram to an address through sendmsg."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.sendmsg([b"x"], [], 0, LOOPBACK)


def request_over_http() -> None:
    """Make a standard-library HTTP request, as a model client would."""
    urllib.request.urlopen(LOOPBACK_URL, timeout=1)


ROUTES = [
    pytest.param(connect_tcp, id="connect"),
    pytest.param(connect_tcp_returning_status, id="connect_ex"),
    pytest.param(connect_through_helper, id="create_connection"),
    pytest.param(connect_through_subclass, id="subclass"),
    pytest.param(send_datagram, id="sendto"),
    pytest.param(
        send_addressed_message,
        id="sendmsg",
        marks=pytest.mark.skipif(
            not hasattr(socket.socket, "sendmsg"), reason="sendmsg does not exist on this system"
        ),
    ),
    pytest.param(request_over_http, id="http"),
    pytest.param(lambda: socket.getaddrinfo("localhost", 9), id="getaddrinfo"),
    pytest.param(lambda: socket.gethostbyname("localhost"), id="gethostbyname"),
    pytest.param(lambda: socket.gethostbyname_ex("localhost"), id="gethostbyname_ex"),
    pytest.param(lambda: socket.gethostbyaddr("127.0.0.1"), id="gethostbyaddr"),
    pytest.param(lambda: socket.getnameinfo(LOOPBACK, 0), id="getnameinfo"),
    pytest.param(lambda: socket.getfqdn("127.0.0.1"), id="getfqdn"),
]


def is_refused(route: Route) -> bool:
    """Report whether the guard, and not the operating system, stopped a route."""
    try:
        route()
    except RuntimeError as error:
        return OFFLINE_PATTERN in str(error)
    except OSError:
        return False
    return False


# Evaluated while pytest imports this module, before any fixture has run.
REFUSED_AT_IMPORT = is_refused(connect_tcp)


@pytest.fixture(scope="session")
def refused_in_session_fixture() -> bool:
    """Try a connection from a fixture that outlives a single test."""
    return is_refused(connect_tcp)


@pytest.fixture(scope="module")
def refused_in_module_fixture() -> bool:
    """Try a connection from a fixture shared by one test module."""
    return is_refused(connect_tcp)


@pytest.mark.parametrize("route", ROUTES)
def test_route_is_refused(route: Route) -> None:
    """Each way of connecting, sending to an address or looking up a name fails."""
    with pytest.raises(RuntimeError, match=OFFLINE_PATTERN):
        route()


def test_connection_is_refused_at_import_time() -> None:
    """Code that runs while a test module is imported is covered."""
    assert REFUSED_AT_IMPORT


def test_connection_is_refused_in_shared_fixtures(
    refused_in_session_fixture: bool, refused_in_module_fixture: bool
) -> None:
    """Fixtures with session and module scope are covered."""
    assert refused_in_session_fixture
    assert refused_in_module_fixture
