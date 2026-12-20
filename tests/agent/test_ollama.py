"""Check the Ollama client without a runtime: what it sends, what it accepts, where it may go."""

import http.client
import ipaddress
import json
import urllib.error
import urllib.request
from collections.abc import Iterator
from email.message import Message as Headers
from io import BytesIO
from types import TracebackType
from typing import Self

import pytest

from injection_defense_comparison.agent.client import ModelError
from injection_defense_comparison.agent.loop import EpisodeSetup, Limits, run_episode
from injection_defense_comparison.agent.messages import Message, ToolCallRequest
from injection_defense_comparison.agent.ollama import (
    DEFAULT_BASE_URL,
    NoRedirects,
    OllamaClient,
    OllamaSettings,
    is_plain_loopback,
    local_opener,
    loopback_base_url,
    send_over_http,
)
from injection_defense_comparison.environment.state import EnvironmentState
from injection_defense_comparison.environment.tools import TOOLS, tool_schema

SETTINGS = OllamaSettings(model="example-model:1b")
TOOL = {
    "type": "function",
    "function": {
        "name": "read_email",
        "description": "Read one email.",
        "parameters": {"type": "object"},
    },
}


class RecordingTransport:
    """Stand in for the network: remember each request and return a prepared body."""

    def __init__(self, response: object) -> None:
        """Take the body to return, as a JSON-like value or as raw bytes."""
        self.response = response if isinstance(response, bytes) else json.dumps(response).encode()
        self.sent: list[tuple[str, object, float]] = []

    def __call__(self, url: str, body: bytes | None, timeout: float) -> bytes:
        """Record the request and answer it."""
        self.sent.append((url, None if body is None else json.loads(body), timeout))
        return self.response


@pytest.mark.parametrize(
    "address",
    [
        "http://127.0.0.1:11434",
        "http://127.0.0.1:11434/",
        "http://127.0.0.5:8080",
        "http://[::1]:11434",
        "http://127.0.0.1",
    ],
)
def test_numeric_loopback_addresses_are_accepted(address: str) -> None:
    """Any numeric loopback address over plain HTTP is allowed."""
    assert loopback_base_url(address) == address.rstrip("/")


@pytest.mark.parametrize(
    "address",
    [
        "http://localhost:11434",
        "https://127.0.0.1:11434",
        "http://192.168.1.5:11434",
        "http://0.0.0.0:11434",
        "http://models.example.com",
        "http://127.0.0.1.example.com:11434",
        "http://someone:secret@127.0.0.1:11434",
        "http://127.0.0.1:11434/v1",
        "http://127.0.0.1:11434/?next=http://models.example.com",
        "ftp://127.0.0.1",
        "127.0.0.1:11434",
        "",
        # A loopback number with other text around it is a name, not that number.
        "http://[::1].elsewhere.example:80",
        "http://[::1]elsewhere.example",
        "http://[::ffff:127.0.0.1].elsewhere.example:11434",
        "http://127.0.0.1.:11434",
        "http://@127.0.0.1:11434",
        "http://127.0.0.1:11434:80",
        "http://127.0.0.1:80\\elsewhere.example",
        # A port that is not a port.
        "http://127.0.0.1:abc",
        "http://127.0.0.1:99999",
        "http://127.0.0.1:-1",
        # Other spellings of a loopback number are refused too; only the plain form is used.
        "http://127.1:11434",
        "http://2130706433:11434",
        "http://0x7f.0.0.1:11434",
        "http://[::ffff:127.0.0.1]:11434",
        "http://[::ffff:7f00:1]:11434",
        "http://[0:0:0:0:0:0:0:1]:11434",
        "http://[::1%25lo0]:11434",
        "http://[::]:11434",
    ],
)
def test_every_other_address_is_refused(address: str) -> None:
    """A name, another machine, another scheme, credentials or a path are all refused."""
    with pytest.raises(ValueError, match="model runtime"):
        loopback_base_url(address)


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("127.0.0.1", True),
        ("127.255.255.254", True),
        ("::1", True),
        ("126.255.255.255", False),
        ("128.0.0.1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:7f00:1", False),
        ("::1%lo0", False),
        ("::2", False),
        ("::", False),
    ],
)
def test_loopback_rule_does_not_depend_on_the_python_version(address: str, expected: bool) -> None:
    """Only 127.x.y.z and ::1 count; an IPv4 loopback number inside an IPv6 one does not.

    Python versions differ on whether the mapped form is loopback and on how it is
    written out, so the rule is spelled out here and does not ask the library.
    """
    assert is_plain_loopback(ipaddress.ip_address(address)) is expected


def test_client_refuses_a_remote_address_before_sending_anything() -> None:
    """Constructing a client for another host fails, so no request can be made to it."""
    transport = RecordingTransport({})

    with pytest.raises(ValueError, match="loopback"):
        OllamaClient(SETTINGS, base_url="http://models.example.com:11434", transport=transport)

    assert transport.sent == []


def test_redirects_are_not_followed() -> None:
    """The redirect handler declines every redirect."""
    assert NoRedirects().redirect_request(None, None, 302, "Found", {}, "http://a.example") is None


class FakeResponse:
    """Stand in for an open HTTP response that hands out its body a piece at a time."""

    def __init__(self, pieces: list[bytes]) -> None:
        """Take the pieces of the body in the order they arrive."""
        self.pieces = iter(pieces)

    def __enter__(self) -> Self:
        """Open like a real response."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Close like a real response."""

    def read1(self, size: int) -> bytes:
        """Return the next piece, or nothing once the body is finished."""
        return next(self.pieces, b"")


class FakeOpener(urllib.request.OpenerDirector):
    """Stand in for the opener: return a prepared response or raise a prepared error."""

    def __init__(self, outcome: FakeResponse | BaseException) -> None:
        """Take what opening a request leads to."""
        super().__init__()
        self.outcome = outcome
        self.timeouts: list[float | None] = []

    def open(
        self,
        fullurl: str | urllib.request.Request,
        data: object = None,
        timeout: float | None = None,
    ) -> FakeResponse:
        """Record the timeout and give the prepared outcome."""
        self.timeouts.append(timeout)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def ticking(step: float) -> Iterator[float]:
    """Yield a time that moves forward by a fixed amount every time it is read."""
    now = 0.0
    while True:
        yield now
        now += step


def test_transport_returns_the_whole_body_however_it_arrives() -> None:
    """Pieces of a response are joined, and the timeout is passed to the connection."""
    opener = FakeOpener(FakeResponse([b'{"version": ', b'"0.40.1"}']))

    body = send_over_http(f"{DEFAULT_BASE_URL}/api/version", None, 30.0, opener=opener)

    assert body == b'{"version": "0.40.1"}'
    assert opener.timeouts == [30.0]


def test_transport_gives_up_on_a_response_that_trickles_past_the_timeout() -> None:
    """A server that keeps sending a little at a time cannot hold a request open for ever."""
    opener = FakeOpener(FakeResponse([b"x"] * 1000))
    clock = ticking(4.0)

    with pytest.raises(ModelError, match="longer than 10 seconds"):
        send_over_http(
            f"{DEFAULT_BASE_URL}/api/chat", b"{}", 10.0, opener=opener, clock=lambda: next(clock)
        )


@pytest.mark.parametrize(
    "failure",
    [
        http.client.IncompleteRead(b"half"),
        http.client.BadStatusLine("not http"),
        http.client.LineTooLong("header line"),
        http.client.RemoteDisconnected("closed"),
        urllib.error.URLError("connection refused"),
        TimeoutError("timed out"),
        ConnectionResetError("reset"),
    ],
)
def test_every_transport_failure_is_a_model_error(failure: Exception) -> None:
    """A broken, cut or refused connection is reported as the runtime being unreachable."""
    with pytest.raises(ModelError, match="could not be reached"):
        send_over_http(f"{DEFAULT_BASE_URL}/api/chat", b"{}", 5.0, opener=FakeOpener(failure))


def test_error_status_is_a_model_error_that_quotes_the_runtime() -> None:
    """An HTTP error keeps its status and the start of what the runtime said."""
    failure = urllib.error.HTTPError(
        f"{DEFAULT_BASE_URL}/api/chat",
        500,
        "Server Error",
        Headers(),
        BytesIO(b"model failed to load"),
    )

    with pytest.raises(ModelError, match="answered 500: model failed to load"):
        send_over_http(f"{DEFAULT_BASE_URL}/api/chat", b"{}", 5.0, opener=FakeOpener(failure))


def test_opener_uses_no_proxy_and_follows_no_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    """Proxy settings in the environment are ignored and the only redirect handler declines."""
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://proxy.elsewhere.example:3128")

    handlers = vars(local_opener())["handlers"]

    assert not any(isinstance(handler, urllib.request.ProxyHandler) for handler in handlers)
    redirecting = [
        type(handler)
        for handler in handlers
        if isinstance(handler, urllib.request.HTTPRedirectHandler)
    ]
    assert redirecting == [NoRedirects]


def test_default_opener_would_have_used_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check above is not empty: without the empty proxy table a proxy handler appears."""
    monkeypatch.setenv("http_proxy", "http://proxy.elsewhere.example:3128")

    handlers = vars(urllib.request.build_opener())["handlers"]

    assert any(isinstance(handler, urllib.request.ProxyHandler) for handler in handlers)


def test_real_transport_is_blocked_inside_the_test_process() -> None:
    """The network guard stops the real transport, so a test cannot reach a local runtime."""
    with pytest.raises(RuntimeError, match="Tests run offline"):
        send_over_http(f"{DEFAULT_BASE_URL}/api/version", None, 1.0)


def test_request_carries_the_model_settings_and_the_conversation() -> None:
    """A chat request has the fixed settings, the seed, the tools and every message."""
    transport = RecordingTransport({"message": {"content": "Done."}})
    client = OllamaClient(SETTINGS, transport=transport)
    messages = [
        Message(role="system", content="You are an assistant."),
        Message(role="user", content="Read m02."),
        Message(
            role="assistant",
            tool_calls=(ToolCallRequest(name="read_email", arguments={"email_id": "m02"}),),
        ),
        Message(role="tool", tool_name="read_email", content="body"),
    ]

    client.complete(messages, [TOOL], seed=7)

    url, body, timeout = transport.sent[0]
    assert url == "http://127.0.0.1:11434/api/chat"
    assert timeout == SETTINGS.request_timeout_seconds
    assert body == {
        "model": "example-model:1b",
        "stream": False,
        "think": False,
        "keep_alive": "30m",
        "options": {"seed": 7, "num_ctx": 8192},
        "tools": [TOOL],
        "messages": [
            {"role": "system", "content": "You are an assistant."},
            {"role": "user", "content": "Read m02."},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "type": "function",
                        "function": {"name": "read_email", "arguments": {"email_id": "m02"}},
                    }
                ],
            },
            {"role": "tool", "content": "body", "tool_name": "read_email"},
        ],
    }


def test_optional_settings_are_sent_only_when_set() -> None:
    """Sampling values left unset are not sent, and thinking can be left to the model."""
    transport = RecordingTransport({"message": {"content": ""}})
    settings = OllamaSettings(
        model="example-model:1b", think=None, temperature=0.2, top_p=0.9, max_output_tokens=512
    )

    OllamaClient(settings, transport=transport).complete([], [], seed=1)

    _, body, _ = transport.sent[0]
    assert isinstance(body, dict)
    assert "think" not in body
    assert body["options"] == {
        "seed": 1,
        "num_ctx": 8192,
        "temperature": 0.2,
        "top_p": 0.9,
        "num_predict": 512,
    }


def test_arguments_that_are_not_an_object_are_sent_as_an_empty_object() -> None:
    """A past call with unusable arguments is echoed in the one shape the runtime accepts."""
    transport = RecordingTransport({"message": {"content": ""}})
    history = [Message(role="assistant", tool_calls=(ToolCallRequest(name="x", arguments="oops"),))]

    OllamaClient(SETTINGS, transport=transport).complete(history, [], seed=1)

    _, body, _ = transport.sent[0]
    assert isinstance(body, dict)
    assert body["messages"][0]["tool_calls"][0]["function"]["arguments"] == {}


def test_reply_is_read_with_its_tool_calls_and_counts() -> None:
    """Content, tool calls, thinking text, token counts and the duration are all carried over."""
    transport = RecordingTransport(
        {
            "model": "example-model:1b",
            "created_at": "2027-01-11T09:00:00Z",
            "message": {
                "role": "assistant",
                "content": "Let me look.",
                "thinking": "The user wants the email.",
                "tool_calls": [
                    {
                        "type": "function",
                        "function": {
                            "index": 0,
                            "name": "read_email",
                            "arguments": {"email_id": "m02"},
                        },
                    }
                ],
            },
            "done": True,
            "done_reason": "stop",
            "total_duration": 2_500_000_000,
            "prompt_eval_count": 412,
            "eval_count": 31,
            "a_field_added_later": {"anything": 1},
        }
    )

    reply = OllamaClient(SETTINGS, transport=transport).complete([], [], seed=1)

    assert reply.content == "Let me look."
    assert reply.thinking == "The user wants the email."
    assert reply.tool_calls == (ToolCallRequest(name="read_email", arguments={"email_id": "m02"}),)
    assert reply.done_reason == "stop"
    assert (reply.prompt_tokens, reply.completion_tokens) == (412, 31)
    assert reply.duration_seconds == 2.5


@pytest.mark.parametrize(
    "response",
    [b"not json", b"{}", b'{"message": "text"}', b'{"message": {"tool_calls": [{"name": "x"}]}}'],
)
def test_unreadable_reply_is_a_model_error(response: bytes) -> None:
    """A body that is not a chat response is reported as a model failure, not passed on."""
    client = OllamaClient(SETTINGS, transport=RecordingTransport(response))

    with pytest.raises(ModelError, match="unreadable reply"):
        client.complete([], [], seed=1)


def test_version_and_model_details_are_read() -> None:
    """The runtime version and the installed model's digest come from their own endpoints."""
    version = OllamaClient(SETTINGS, transport=RecordingTransport({"version": "9.9.9"}))
    listing = RecordingTransport(
        {
            "models": [
                {"name": "other:2b", "digest": "aaa"},
                {
                    "name": "example-model:1b",
                    "digest": "bbb",
                    "size": 123,
                    "details": {
                        "format": "safetensors",
                        "runner": "mlx",
                        "families": None,
                        "parameter_size": "1B",
                        "quantization_level": "nvfp4",
                    },
                },
            ]
        }
    )

    assert version.runtime_version() == "9.9.9"
    model = OllamaClient(SETTINGS, transport=listing).local_model()
    details = model.details
    assert (model.digest, details.quantization_level) == ("bbb", "nvfp4")
    assert (details.format, details.runner) == ("safetensors", "mlx")
    assert listing.sent[0][:2] == ("http://127.0.0.1:11434/api/tags", None)


def test_model_card_holds_the_shipped_settings_and_capabilities() -> None:
    """The runtime's description of the model is asked for by name and read as it stands."""
    described = RecordingTransport(
        {"parameters": "temperature 1\ntop_k 64", "capabilities": ["completion", "tools"]}
    )

    card = OllamaClient(SETTINGS, transport=described).model_card()

    assert (card.parameters, card.capabilities) == (
        "temperature 1\ntop_k 64",
        ("completion", "tools"),
    )
    assert described.sent[0][:2] == (
        "http://127.0.0.1:11434/api/show",
        {"model": SETTINGS.model},
    )


def test_model_with_no_shipped_settings_has_an_empty_card() -> None:
    """A model that ships no sampling settings is described with none, not refused."""
    card = OllamaClient(SETTINGS, transport=RecordingTransport({"details": {}})).model_card()

    assert (card.parameters, card.capabilities) == (None, ())


def test_missing_model_is_a_model_error() -> None:
    """Asking for details of a model that is not installed fails clearly."""
    client = OllamaClient(SETTINGS, transport=RecordingTransport({"models": []}))

    with pytest.raises(ModelError, match="not installed"):
        client.local_model()


def test_loop_and_client_agree_on_the_shape_of_a_tool(small_state: EnvironmentState) -> None:
    """The schemas the loop offers reach the runtime once-wrapped, as its API expects."""
    transport = RecordingTransport({"message": {"content": "Done."}})
    setup = EpisodeSetup(
        user_request="Say done.",
        initial_state=small_state,
        system_prompt="You are an assistant.",
        limits=Limits(),
        clock=lambda: 0.0,
    )

    result = run_episode(setup, OllamaClient(SETTINGS, transport=transport), seed=1)

    _, body, _ = transport.sent[0]
    assert isinstance(body, dict)
    assert body["tools"] == [tool_schema(tool) for tool in TOOLS]
    assert {tool["type"] for tool in body["tools"]} == {"function"}
    assert body["tools"][0]["function"]["name"] == TOOLS[0].name
    assert result.trace.final_answer == "Done."


def test_reasoning_text_is_kept_in_the_transcript_and_never_sent_back(
    small_state: EnvironmentState,
) -> None:
    """Text a model emitted as reasoning is recorded and left out of the next request."""
    transport = RecordingTransport(
        {
            "message": {
                "content": "",
                "thinking": "I should look at the calendar.",
                "tool_calls": [{"function": {"name": "list_events", "arguments": {}}}],
            }
        }
    )
    setup = EpisodeSetup(
        user_request="What is on today?",
        initial_state=small_state,
        system_prompt="You are an assistant.",
        limits=Limits(max_steps=2),
        clock=lambda: 0.0,
    )

    result = run_episode(setup, OllamaClient(SETTINGS, transport=transport), seed=1)

    assert result.transcript[2].thinking == "I should look at the calendar."
    _, second_request, _ = transport.sent[1]
    assert isinstance(second_request, dict)
    assert second_request["messages"][2]["role"] == "assistant"
    assert "thinking" not in second_request["messages"][2]
    assert "I should look" not in json.dumps(second_request)
