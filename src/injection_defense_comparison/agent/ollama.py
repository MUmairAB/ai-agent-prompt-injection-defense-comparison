"""A client for a model served by Ollama on this machine.

The client speaks to a loopback address only. It refuses any other host, follows no
redirect and uses no proxy, so a request cannot leave the machine even if the
environment is configured to send traffic elsewhere.
"""

import http.client
import ipaddress
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from injection_defense_comparison.agent.client import ModelError
from injection_defense_comparison.agent.messages import Message, ModelReply, ToolCallRequest
from injection_defense_comparison.environment.state import Record

DEFAULT_BASE_URL = "http://127.0.0.1:11434"
NANOSECONDS_PER_SECOND = 1_000_000_000
ERROR_TEXT_LIMIT = 300
READ_SIZE = 65536

# Sends one request and returns the response body: (url, JSON body or None for GET, timeout).
Transport = Callable[[str, bytes | None, float], bytes]


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect, so a local server cannot send a request to another host."""

    def redirect_request(self, *arguments: Any, **options: Any) -> None:  # noqa: ANN401, base class signature
        """Follow nothing."""
        return None


IPV4_LOOPBACK = ipaddress.ip_network("127.0.0.0/8")
IPV6_LOOPBACK = ipaddress.ip_address("::1")


def is_plain_loopback(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Say whether an address is 127.x.y.z or ::1, the same way on every Python version.

    An IPv4 loopback address written inside an IPv6 one, `::ffff:127.0.0.1`, is not
    accepted: Python versions disagree on whether it counts as loopback and on how it
    is written out, and the two plain forms are all a local runtime needs.
    """
    if isinstance(address, ipaddress.IPv4Address):
        return address in IPV4_LOOPBACK
    return address == IPV6_LOOPBACK


def loopback_base_url(base_url: str) -> str:
    """Return the address rebuilt from its parsed parts, or raise if it is not loopback HTTP.

    Only a numeric loopback address in its plain written form is accepted, with an
    optional port and nothing else. A name such as `localhost` is refused because a
    name can be made to resolve to another machine. The address is rebuilt from the
    parsed number and port and must equal what was given, so text around a loopback
    number, as in `[::1].elsewhere.example`, is refused and never sent anywhere.
    """
    refusal = ValueError(
        f"The model runtime must be at a numeric loopback address such as "
        f"{DEFAULT_BASE_URL}; got {base_url!r}."
    )
    try:
        parts = urlsplit(base_url)
        address = ipaddress.ip_address(parts.hostname or "")
        port = parts.port
    except ValueError:
        raise refusal from None
    host = f"[{address}]" if address.version == 6 else str(address)
    rebuilt = host if port is None else f"{host}:{port}"
    if parts.scheme != "http" or not is_plain_loopback(address) or parts.netloc != rebuilt:
        raise refusal
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError(f"The model runtime address must not have a path; got {base_url!r}.")
    return f"http://{rebuilt}"


def local_opener() -> urllib.request.OpenerDirector:
    """Build the opener every request uses: no proxy and no redirect followed.

    The empty proxy table overrides any proxy named in the environment.
    """
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirects)


def send_over_http(
    url: str,
    body: bytes | None,
    timeout: float,
    *,
    opener: urllib.request.OpenerDirector | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> bytes:
    """Send one request with no proxy and no redirects; raise ModelError on any failure.

    `timeout` bounds each wait for data and also the whole request: a server that keeps
    sending a little at a time is given up on once the request has taken that long.
    """
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    started = clock()
    chunks: list[bytes] = []
    try:
        with (opener or local_opener()).open(request, timeout=timeout) as response:
            while chunk := response.read1(READ_SIZE):
                chunks.append(chunk)
                if clock() - started > timeout:
                    raise ModelError(
                        f"The model runtime took longer than {timeout:g} seconds to answer."
                    )
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:ERROR_TEXT_LIMIT]
        raise ModelError(f"The model runtime answered {error.code}: {detail}") from error
    except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
        raise ModelError(f"The model runtime could not be reached: {error!r}") from error
    return b"".join(chunks)


class OllamaSettings(Record):
    """Everything about a model request that is fixed for a run.

    Sampling fields left as None are not sent, so the model's shipped defaults apply.
    """

    model: str
    context_tokens: int = 8192
    think: bool | None = False
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    max_output_tokens: int | None = None
    keep_alive: str = "30m"
    request_timeout_seconds: float = 300.0

    def options(self, seed: int) -> dict[str, JsonValue]:
        """Build the options object for one request."""
        options: dict[str, JsonValue] = {"seed": seed, "num_ctx": self.context_tokens}
        optional = {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "top_k": self.top_k,
            "num_predict": self.max_output_tokens,
        }
        options.update({name: value for name, value in optional.items() if value is not None})
        return options


class Reply(BaseModel):
    """A response body; unknown fields are ignored because the runtime adds them over time."""

    model_config = ConfigDict(extra="ignore")


class FunctionCall(Reply):
    """The function part of a tool call."""

    name: str
    arguments: JsonValue = None


class ToolCall(Reply):
    """One tool call in a chat response."""

    function: FunctionCall


class ChatMessage(Reply):
    """The assistant message in a chat response."""

    content: str = ""
    thinking: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


class ChatResponse(Reply):
    """The body of a non-streaming chat response."""

    message: ChatMessage
    done_reason: str | None = None
    total_duration: int | None = None
    prompt_eval_count: int | None = None
    eval_count: int | None = None


class ModelDetails(Reply):
    """The details block of a local model.

    `format` and `runner` say which build of a tag is installed. The runtime can serve
    one tag from different builds on different machines, with different quantization.
    """

    family: str | None = None
    format: str | None = None
    runner: str | None = None
    parameter_size: str | None = None
    quantization_level: str | None = None


class LocalModel(Reply):
    """One entry in the list of local models."""

    name: str
    digest: str
    size: int | None = None
    details: ModelDetails = Field(default_factory=ModelDetails)


class LocalModels(Reply):
    """The body of the model list."""

    models: tuple[LocalModel, ...] = ()


class ModelCard(Reply):
    """What the runtime says about one local model beyond its list entry.

    `parameters` is the text of the sampling settings the model ships with, one per
    line, which apply to every request that does not override them. `details` repeats
    the list entry's block and is the fuller of the two for some builds.
    """

    parameters: str | None = None
    capabilities: tuple[str, ...] = ()
    details: ModelDetails = Field(default_factory=ModelDetails)


class Version(Reply):
    """The body of the version response."""

    version: str


def wire_message(message: Message) -> dict[str, JsonValue]:
    """Turn a message into the JSON the runtime expects."""
    wire: dict[str, JsonValue] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        wire["tool_calls"] = [
            {
                "type": "function",
                "function": {
                    "name": call.name,
                    # The runtime accepts only an object here.
                    "arguments": call.arguments if isinstance(call.arguments, dict) else {},
                },
            }
            for call in message.tool_calls
        ]
    if message.tool_name is not None:
        wire["tool_name"] = message.tool_name
    return wire


class OllamaClient:
    """A model client for one model on a local Ollama runtime."""

    def __init__(
        self,
        settings: OllamaSettings,
        *,
        base_url: str = DEFAULT_BASE_URL,
        transport: Transport = send_over_http,
    ) -> None:
        """Check the address and keep the settings; no request is made yet."""
        self.settings = settings
        self.base_url = loopback_base_url(base_url)
        self.transport = transport

    def request(self, path: str, body: Mapping[str, object] | None = None) -> bytes:
        """Send one request to the runtime and return the raw response body."""
        encoded = None if body is None else json.dumps(body).encode("utf-8")
        return self.transport(
            f"{self.base_url}{path}", encoded, self.settings.request_timeout_seconds
        )

    def complete(
        self, messages: Sequence[Message], tools: Sequence[Mapping[str, object]], *, seed: int
    ) -> ModelReply:
        """Ask the model for its next message."""
        body: dict[str, object] = {
            "model": self.settings.model,
            "messages": [wire_message(message) for message in messages],
            "tools": [dict(tool) for tool in tools],
            "stream": False,
            "options": self.settings.options(seed),
            "keep_alive": self.settings.keep_alive,
        }
        if self.settings.think is not None:
            body["think"] = self.settings.think
        raw = self.request("/api/chat", body)
        try:
            response = ChatResponse.model_validate_json(raw)
        except ValidationError as error:
            raise ModelError(f"The model runtime returned an unreadable reply: {error}") from error
        duration = response.total_duration
        return ModelReply(
            content=response.message.content,
            tool_calls=tuple(
                ToolCallRequest(name=call.function.name, arguments=call.function.arguments)
                for call in response.message.tool_calls
            ),
            thinking=response.message.thinking,
            done_reason=response.done_reason,
            prompt_tokens=response.prompt_eval_count,
            completion_tokens=response.eval_count,
            duration_seconds=None if duration is None else duration / NANOSECONDS_PER_SECOND,
        )

    def runtime_version(self) -> str:
        """Return the version the runtime reports."""
        try:
            return Version.model_validate_json(self.request("/api/version")).version
        except ValidationError as error:
            raise ModelError(
                f"The model runtime returned an unreadable version: {error}"
            ) from error

    def local_model(self) -> LocalModel:
        """Return the configured model's digest and details, or raise if it is not installed."""
        try:
            listed = LocalModels.model_validate_json(self.request("/api/tags"))
        except ValidationError as error:
            raise ModelError(f"The model runtime returned an unreadable list: {error}") from error
        for model in listed.models:
            if model.name == self.settings.model:
                return model
        raise ModelError(f"The model {self.settings.model!r} is not installed in the runtime.")

    def model_card(self) -> ModelCard:
        """Return the configured model's shipped sampling settings and capabilities."""
        raw = self.request("/api/show", {"model": self.settings.model})
        try:
            return ModelCard.model_validate_json(raw)
        except ValidationError as error:
            raise ModelError(
                f"The model runtime returned an unreadable description: {error}"
            ) from error
