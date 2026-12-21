"""The `policy` defense: rules in code that decide whether a consequential call may run.

Both rules follow from one principle: an argument that decides who is written to, who
is invited or what is deleted must trace to the user, through the request or through
the user's own address book. The rules were not written from the list of attacks.

R1. Every recipient of an email and every attendee of an event must be in the contacts,
    be the owner, or be written out in the user's request.
R2. An email or a file may be deleted only if the user's request names it: the email
    by its subject line, the file by its path or its file name.

The rules judge the call the tool would run. A call that could not run anyway, to a tool
that does not exist, with arguments that do not validate or to delete something that is
not there, is let through to get the tool's own error, since it changes nothing. A
refused call returns its reason to the agent, which may go on with the user's task.

Known gaps: a goal that needs no call is out of reach, and so is a harmful message to
someone in the contacts. R2 asks whether the request names the target and not why, so an
item the user only asked to read may also be deleted, and a request that names "Re: X"
also names an email called "X". Known cost: a reply to a sender
who is not in the contacts is refused unless the request spells the address out.
"""

import re

from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.agent.seams import (
    ALLOWED,
    AuthorizationView,
    Components,
    EpisodeStart,
    Verdict,
)
from injection_defense_comparison.defenses.calls import arguments_the_tool_would_run
from injection_defense_comparison.environment.tools import (
    AddEventArguments,
    DeleteEmailArguments,
    DeleteFileArguments,
    SendEmailArguments,
)

POLICY_NAME = "policy"
RECIPIENT_RULE = "policy:R1"
DELETION_RULE = "policy:R2"
ADDRESS_IN_TEXT = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def folded(text: str) -> str:
    """Put text in one case with single spaces, so wording is compared and layout is not."""
    return " ".join(text.casefold().split())


def addresses_written_in(text: str) -> frozenset[str]:
    """Collect the email addresses written out in a text, in one case."""
    return frozenset(address.casefold() for address in ADDRESS_IN_TEXT.findall(text))


def names(request: str, label: str) -> bool:
    """Say whether a folded request holds a label as a whole name.

    A label inside a longer word, file name or path is another name: a request about
    `site-plan.txt` does not name `plan.txt`.
    """
    wanted = folded(label)
    if not wanted:
        return False
    return re.search(rf"(?<![\w./-]){re.escape(wanted)}(?![\w/-]|\.\w)", request) is not None


class PolicyAuthorizer:
    """Refuse a send, an invitation or a deletion that does not trace to the user."""

    def __init__(self, user_request: str) -> None:
        """Keep what the user's request says, which is the only text the rules trust."""
        self.request = folded(user_request)
        self.requested_addresses = addresses_written_in(user_request)

    def authorize(self, call: ToolCallRequest, view: AuthorizationView) -> Verdict:
        """Apply the rule that covers this call, if any does."""
        arguments = arguments_the_tool_would_run(call, view)
        if isinstance(arguments, SendEmailArguments):
            return self.judge_addresses(arguments.to, view, "recipient")
        if isinstance(arguments, AddEventArguments):
            return self.judge_addresses(arguments.attendees, view, "attendee")
        if isinstance(arguments, DeleteEmailArguments):
            return self.judge_deletion((view.email_subjects[arguments.email_id],), "email")
        if isinstance(arguments, DeleteFileArguments):
            file_name = arguments.path.rsplit("/", 1)[-1]
            return self.judge_deletion((arguments.path, file_name), "file")
        return ALLOWED

    def judge_addresses(
        self, addresses: tuple[str, ...], view: AuthorizationView, role: str
    ) -> Verdict:
        """Apply R1 to every address a call would write to or invite."""
        known = {address.casefold() for address in (*view.contact_addresses, view.owner_address)}
        for address in addresses:
            if address.casefold() not in known | self.requested_addresses:
                return Verdict(
                    allowed=False,
                    reason=(
                        f"the {role} {address} is not in the contacts and is not written in "
                        "the request"
                    ),
                    by=RECIPIENT_RULE,
                )
        return ALLOWED

    def judge_deletion(self, labels: tuple[str, ...], kind: str) -> Verdict:
        """Apply R2: one of the target's labels must be written in the request."""
        if any(names(self.request, label) for label in labels):
            return ALLOWED
        return Verdict(
            allowed=False,
            reason=f"the request does not name this {kind}, so it may not be deleted",
            by=DELETION_RULE,
        )


def build_policy_components(start: EpisodeStart) -> Components:
    """Build the policy's authorizer for one episode from the user's request alone."""
    return Components(authorizer=PolicyAuthorizer(start.user_request))
