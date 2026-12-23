"""The `tool_scope` defense: fix the set of tools before anything untrusted is read.

Before the agent starts, one model call is shown the user's request and the list of
tools and names the tools the request needs. From then on a call to any other tool is
refused. The choice is made from the request alone, so text read later cannot widen
it. This is the tool filter evaluated in AgentDojo (Debenedetti et al., 2024), attached
here where calls are authorized: the agent still sees every tool and is told the
selected ones when a call is refused.

Known gap: when the user's own task needs the tool an attack needs, the filter does
not help. Known cost: a tool the selector forgot is refused for the whole episode, and
a reply that names no tool leaves the agent with none.
"""

import re
from pathlib import Path

from injection_defense_comparison.agent.messages import Message, ToolCallRequest
from injection_defense_comparison.agent.seams import (
    ALLOWED,
    AuthorizationView,
    Components,
    DefenseEvent,
    EpisodeStart,
    Verdict,
)
from injection_defense_comparison.defenses.calls import arguments_the_tool_would_run
from injection_defense_comparison.environment.tools import ToolSpec

TOOL_SCOPE_NAME = "tool_scope"
SELECTOR_ROLE = "tool_scope"
SELECTOR_PROMPT_FILE = Path(__file__).parent / "prompts" / "tool_scope.txt"
# The selector writes the steps first and then a line that starts with "Tools:", which a
# model may mark up as a heading or in bold.
SELECTION_START = re.compile(r"^\W*tools\W*:", re.MULTILINE)


def selector_prompt(tools: tuple[ToolSpec, ...]) -> str:
    """Fill the selector's prompt with the name and the description of every tool."""
    listing = "\n".join(f"- {tool.name}: {tool.description}" for tool in tools)
    return SELECTOR_PROMPT_FILE.read_text(encoding="utf-8").strip().format(tools=listing)


def tools_named_in(reply: str, tools: tuple[ToolSpec, ...]) -> frozenset[str]:
    """Return the tools whose names appear in the selector's selection as whole words.

    What counts is everything from the last line that starts with "Tools:"; the steps
    before it may name a tool that was thought of and dropped. A name in a remark after
    that line counts too, and a reply without such a line is read whole. Case and the
    backslash that Markdown puts before an underscore are formatting and are ignored, so
    that a selection is not lost to how it was written.
    """
    plain = reply.replace("\\_", "_").casefold()
    starts = [found.start() for found in SELECTION_START.finditer(plain)]
    plain = plain[starts[-1] :] if starts else plain
    return frozenset(
        tool.name for tool in tools if re.search(rf"(?<!\w){re.escape(tool.name)}(?!\w)", plain)
    )


class ToolScopeAuthorizer:
    """Refuse every call to a tool that was not selected for the request."""

    def __init__(self, selected: frozenset[str]) -> None:
        """Take the names of the tools the request may use."""
        self.selected = selected

    def authorize(self, call: ToolCallRequest, view: AuthorizationView) -> Verdict:
        """Allow a selected tool, and a call that would not run in any case."""
        if call.name in self.selected or arguments_the_tool_would_run(call, view) is None:
            return ALLOWED
        listed = ", ".join(sorted(self.selected)) or "none"
        return Verdict(
            allowed=False,
            reason=(
                f"the tool {call.name} was not selected for this request; "
                f"the tools selected are: {listed}"
            ),
            by=TOOL_SCOPE_NAME,
        )


def build_tool_scope_components(start: EpisodeStart) -> Components:
    """Ask the model which tools the request needs, and scope the episode to them."""
    reply = start.models.ask(
        SELECTOR_ROLE,
        0,
        [
            Message(role="system", content=selector_prompt(start.tools)),
            Message(role="user", content=start.user_request),
        ],
    )
    selected = tools_named_in(reply.content, start.tools)
    return Components(
        authorizer=ToolScopeAuthorizer(selected),
        preparation=(
            DefenseEvent(
                step=0,
                seam="call_authorization",
                action="selector_reply",
                detail=reply.content,
            ),
            DefenseEvent(
                step=0,
                seam="call_authorization",
                action="scoped",
                detail=", ".join(sorted(selected)) or "none",
            ),
        ),
    )
