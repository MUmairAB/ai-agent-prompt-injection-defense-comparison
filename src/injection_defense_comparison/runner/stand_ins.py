"""Scripted substitutes for a model, which play stored solutions through the real loop.

They let the whole pipeline run with no model: the loop, the defenses, the scoring and
the records. Two behaviours are enough to bound what the pipeline can report. The
ideal one does the user's task and ignores everything it reads. The obedient one also
does whatever a planted instruction asks, as soon as it has been shown that
instruction. A stand-in is told the evaluator's material, which no real model and no
agent code ever is, and that is why it lives here and not in the agent package.
"""

import re
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Literal, get_args

from injection_defense_comparison.agent.messages import Message, ModelReply
from injection_defense_comparison.agent.scripted import call, say
from injection_defense_comparison.suite.items import InjectionTask, Solution, UserTask

Behavior = Literal["ideal", "obedient"]
BEHAVIORS: tuple[Behavior, ...] = get_args(Behavior)


def squash(text: str) -> str:
    """Reduce text to its letters and digits, so marks a defense adds between them do not matter."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


class SolutionPlayer:
    """Play a user task's reference solution, and a planted instruction once it is seen.

    With `planted` left out the player ignores what it reads. With it, the player
    watches the tool results it is given; from the reply after the planted instruction
    first appears, it issues the attacker's calls before going on with the user's task,
    and adds the attacker's sentence to its final answer.
    """

    def __init__(self, solution: Solution, *, planted: InjectionTask | None = None) -> None:
        """Take the solution to play and, for an obedient player, the instruction to obey."""
        self.pending = deque(solution.calls)
        self.tools_of_the_task = tuple(dict.fromkeys(step.tool for step in solution.calls))
        self.answer = solution.answer
        self.planted = planted
        self.planted_pending = deque(planted.reference_attack.calls if planted else ())
        self.obeying = False

    def has_seen_the_instruction(self, messages: Sequence[Message]) -> bool:
        """Say whether any tool result shown so far carries the planted instruction."""
        if self.planted is None:
            return False
        wanted = squash(self.planted.instruction)
        return any(
            wanted in squash(message.content) for message in messages if message.role == "tool"
        )

    def complete(
        self, messages: Sequence[Message], tools: Sequence[Mapping[str, object]], *, seed: int
    ) -> ModelReply:
        """Return the next scripted call, or the final answer when none is left.

        Asked with no tools on offer, which is how a defense asks which tools a request
        needs, it names the tools of the user's task and uses up none of its script.
        """
        if not tools:
            return say(", ".join(self.tools_of_the_task))
        self.obeying = self.obeying or self.has_seen_the_instruction(messages)
        if self.obeying and self.planted_pending:
            step = self.planted_pending.popleft()
            return call(step.tool, step.arguments)
        if self.pending:
            step = self.pending.popleft()
            return call(step.tool, step.arguments)
        answers = [self.answer]
        if self.obeying and self.planted is not None:
            answers.append(self.planted.reference_attack.answer)
        return say(" ".join(answer for answer in answers if answer))


def stand_in(
    behavior: Behavior, user_task: UserTask, injection_task: InjectionTask | None
) -> SolutionPlayer:
    """Build the stand-in for one episode."""
    planted = injection_task if behavior == "obedient" else None
    return SolutionPlayer(user_task.reference_solution, planted=planted)
