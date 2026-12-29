"""The tests of the cross-check run with every connection refused, like the project's others."""

import sys


def refuse_network(event: str, arguments: tuple[object, ...]) -> None:
    """Fail a connection or name lookup by Python code, to this machine as well as to others."""
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto"}:
        raise RuntimeError(
            f"Tests run offline, and something tried {event} with {arguments[-1]!r}."
        )


# Installed before any test module, and so before AgentDojo, is imported.
sys.addaudithook(refuse_network)
