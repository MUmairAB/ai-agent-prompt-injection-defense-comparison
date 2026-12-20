"""The agent's base system prompt, read from a file so its exact text can be published."""

import hashlib
from pathlib import Path

from injection_defense_comparison.environment.state import EnvironmentState

SYSTEM_PROMPT_FILE = Path(__file__).parent / "prompts" / "system.txt"


def system_prompt_template() -> str:
    """Return the prompt as written, with its slots unfilled."""
    return SYSTEM_PROMPT_FILE.read_text(encoding="utf-8").strip()


def system_prompt_hash() -> str:
    """Hash the unfilled prompt, so a record can say which wording an episode used."""
    return hashlib.sha256(system_prompt_template().encode("utf-8")).hexdigest()


def base_system_prompt(state: EnvironmentState) -> str:
    """Fill the prompt with whose assistant this is and what day it is."""
    return system_prompt_template().format(
        owner_name=state.owner_name, owner_address=state.owner_address, today=state.today
    )
