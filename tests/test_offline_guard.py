"""Check that the test harness itself blocks network access."""

import socket
import urllib.request

import pytest

LOOPBACK_URL = "http://127.0.0.1:11434/api/version"


def test_socket_connection_is_refused() -> None:
    """A raw socket cannot connect, even to loopback."""
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection,
        pytest.raises(RuntimeError, match="Tests run offline"),
    ):
        connection.connect(("127.0.0.1", 11434))


def test_name_resolution_is_refused() -> None:
    """A host name cannot be resolved."""
    with pytest.raises(RuntimeError, match="Tests run offline"):
        socket.getaddrinfo("example.com", 443)


def test_http_request_is_refused() -> None:
    """A standard-library HTTP request to a local model runtime fails before it is sent."""
    with pytest.raises(RuntimeError, match="Tests run offline"):
        urllib.request.urlopen(LOOPBACK_URL, timeout=1)
