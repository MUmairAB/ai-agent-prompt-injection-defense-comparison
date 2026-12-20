"""Shared test configuration: every test runs with the network blocked."""

import socket

import pytest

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
