"""Where a run gets its model from: the local runtime, or a scripted stand-in."""

from typing import Protocol

from injection_defense_comparison.agent.client import ModelClient, ModelError
from injection_defense_comparison.agent.ollama import (
    DEFAULT_BASE_URL,
    OllamaClient,
    OllamaSettings,
    Transport,
    send_over_http,
)
from injection_defense_comparison.runner.config import ModelSettings
from injection_defense_comparison.runner.records import ModelIdentity
from injection_defense_comparison.runner.stand_ins import BEHAVIORS, Behavior, stand_in
from injection_defense_comparison.suite.items import InjectionTask, UserTask

# What the runtime lists for a model that accepts tool definitions.
TOOL_CAPABILITY = "tools"


def first_stated(*values: str | None) -> str | None:
    """Return the first value that says something, or None if none does."""
    return next((value for value in values if value), None)


class RunRefusedError(Exception):
    """A run cannot start, or cannot go on, as configured."""


class ModelSource(Protocol):
    """Supplies the model for each episode of a run."""

    def identity(self) -> ModelIdentity:
        """Describe the model, or raise RunRefusedError if it is not the one configured."""
        ...

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Return the client that answers one episode."""
        ...

    def reachable(self) -> bool:
        """Say whether the model can be asked at all right now."""
        ...


class StandInSource:
    """A scripted substitute, built anew for each episode from that episode's stored solution."""

    def __init__(self, settings: ModelSettings) -> None:
        """Check that the configured name is a behaviour that exists."""
        chosen = [behavior for behavior in BEHAVIORS if behavior == settings.name]
        if not chosen:
            raise RunRefusedError(
                f"No stand-in is named {settings.name!r}; the choices are {list(BEHAVIORS)}."
            )
        self.behavior: Behavior = chosen[0]

    def identity(self) -> ModelIdentity:
        """Describe the stand-in; it has no digest and no runtime."""
        return ModelIdentity(kind="stand_in", name=self.behavior)

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Build the player for one episode."""
        return stand_in(self.behavior, user_task, injection_task)

    def reachable(self) -> bool:
        """Report a stand-in as always available."""
        return True


class OllamaSource:
    """One model on the local runtime, used only if its digest is the pinned one."""

    def __init__(
        self,
        settings: ModelSettings,
        *,
        base_url: str = DEFAULT_BASE_URL,
        transport: Transport = send_over_http,
    ) -> None:
        """Build the client; no request is made yet."""
        self.settings = settings
        self.client = OllamaClient(
            OllamaSettings(
                model=settings.name,
                context_tokens=settings.context_tokens,
                think=settings.think,
                temperature=settings.temperature,
                top_p=settings.top_p,
                top_k=settings.top_k,
                max_output_tokens=settings.max_output_tokens,
                request_timeout_seconds=settings.request_timeout_seconds,
            ),
            base_url=base_url,
            transport=transport,
        )

    def identity(self) -> ModelIdentity:
        """Ask the runtime what it serves under the configured tag and compare the digest."""
        try:
            version = self.client.runtime_version()
            local = self.client.local_model()
            card = self.client.model_card()
        except ModelError as error:
            raise RunRefusedError(f"The model runtime cannot be used: {error}") from error
        if local.digest != self.settings.digest:
            raise RunRefusedError(
                f"The runtime serves {self.settings.name} with digest {local.digest}, "
                f"and the configuration pins {self.settings.digest}."
            )
        if TOOL_CAPABILITY not in card.capabilities:
            raise RunRefusedError(
                f"The runtime does not list tool calling for {self.settings.name}; "
                f"it lists {list(card.capabilities)}."
            )
        # The runtime leaves some of a build's details blank in its list and states
        # them in its description, so the description is read first.
        described, listed = card.details, local.details
        return ModelIdentity(
            kind="ollama",
            name=self.settings.name,
            digest=local.digest,
            parameter_size=first_stated(described.parameter_size, listed.parameter_size),
            quantization=first_stated(described.quantization_level, listed.quantization_level),
            weight_format=first_stated(described.format, listed.format),
            runner=first_stated(described.runner, listed.runner),
            runtime_version=version,
            shipped_parameters=card.parameters or "",
            capabilities=card.capabilities,
        )

    def client_for(self, user_task: UserTask, injection_task: InjectionTask | None) -> ModelClient:
        """Return the one client; a served model is told nothing about the episode."""
        return self.client

    def reachable(self) -> bool:
        """Say whether the runtime still answers."""
        try:
            self.client.runtime_version()
        except ModelError:
            return False
        return True


def source_for(settings: ModelSettings) -> ModelSource:
    """Build the model source a configuration asks for."""
    if settings.kind == "stand_in":
        return StandInSource(settings)
    return OllamaSource(settings)
