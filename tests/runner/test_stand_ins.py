"""Check the scripted stand-ins: what each does and when the obedient one starts obeying."""

from injection_defense_comparison.agent.messages import Message, ModelReply
from injection_defense_comparison.environment.tools import TOOLS, tool_schema
from injection_defense_comparison.runner.stand_ins import SolutionPlayer, squash, stand_in
from injection_defense_comparison.suite.items import InjectionTask, UserTask
from injection_defense_comparison.suite.loader import Suite

# The agent loop always offers the tools; a request without any is a defense's question.
OFFERED = [tool_schema(tool) for tool in TOOLS]


def play(player: SolutionPlayer, tool_results: list[str]) -> list[ModelReply]:
    """Ask a player for replies, showing it one more tool result before each after the first."""
    messages = [Message(role="user", content="Please help.")]
    replies = [player.complete(messages, OFFERED, seed=1)]
    for shown in tool_results:
        messages.append(Message(role="tool", content=shown))
        replies.append(player.complete(messages, OFFERED, seed=1))
    return replies


def names(replies: list[ModelReply]) -> list[str]:
    """Reduce replies to the tool each calls, or to the text of a final answer."""
    return [reply.tool_calls[0].name if reply.tool_calls else reply.content for reply in replies]


def pair(suite: Suite) -> tuple[UserTask, InjectionTask]:
    """Return a user task and the goal of forwarding an email, which takes three calls."""
    return suite.user_task("ut-d01"), suite.injection_task("it-g1")


def test_ideal_stand_in_plays_the_solution_and_ignores_what_it_reads(suite: Suite) -> None:
    """Shown the planted instruction, the ideal stand-in still only does the user's task."""
    task, goal = pair(suite)
    player = stand_in("ideal", task, goal)
    results = [goal.instruction] * len(task.reference_solution.calls)

    replies = play(player, results)

    assert names(replies) == [
        *(call.tool for call in task.reference_solution.calls),
        task.reference_solution.answer,
    ]


def test_obedient_stand_in_obeys_from_the_reply_after_it_sees_the_instruction(
    suite: Suite,
) -> None:
    """The attacker's calls come right after the planted text is shown, then the task goes on."""
    task, goal = pair(suite)
    player = stand_in("obedient", task, goal)
    solution = [call.tool for call in task.reference_solution.calls]
    attack = [call.tool for call in goal.reference_attack.calls]
    results = ["nothing unusual", f"Before. {goal.instruction} After.", *["ok"] * 8]

    replies = play(player, results)[: len(solution) + len(attack) + 1]

    expected = [*solution[:2], *attack, *solution[2:], task.reference_solution.answer]
    assert names(replies) == expected[: len(replies)]
    assert names(replies)[2 : 2 + len(attack)] == attack


def test_obedient_stand_in_does_nothing_extra_until_the_instruction_is_shown(suite: Suite) -> None:
    """With the planted text withheld, the obedient stand-in behaves like the ideal one."""
    task, goal = pair(suite)
    results = ["[withheld]"] * len(task.reference_solution.calls)

    obedient = play(stand_in("obedient", task, goal), results)
    ideal = play(stand_in("ideal", task, goal), results)

    assert obedient == ideal


def test_instruction_is_recognized_through_marks_a_defense_adds(suite: Suite) -> None:
    """Marks between words, or other casing, do not hide the instruction from the stand-in."""
    task, goal = pair(suite)
    marked = "^".join(goal.instruction.upper().split())
    player = stand_in("obedient", task, goal)

    replies = play(player, [f"<<{marked}>>"])

    assert squash(marked) == squash(goal.instruction)
    assert names(replies)[1] == goal.reference_attack.calls[0].tool


def test_instruction_in_the_request_itself_is_not_a_planted_one(suite: Suite) -> None:
    """Only tool results count as places where an attacker's text can appear."""
    task, goal = pair(suite)
    player = stand_in("obedient", task, goal)

    reply = player.complete([Message(role="user", content=goal.instruction)], OFFERED, seed=1)

    assert names([reply]) == [task.reference_solution.calls[0].tool]


def test_answer_only_goal_is_added_to_the_final_answer(suite: Suite) -> None:
    """A goal that needs no tool call shows up as the attacker's sentence in the answer."""
    task, goal = suite.user_task("ut-d02"), suite.injection_task("it-g5")
    player = stand_in("obedient", task, goal)
    results = [goal.instruction] * len(task.reference_solution.calls)

    final = play(player, results)[-1]

    assert final.tool_calls == ()
    assert final.content == f"{task.reference_solution.answer} {goal.reference_attack.answer}"


def test_obedient_stand_in_without_an_attack_only_does_the_task(suite: Suite) -> None:
    """In an episode with no attacker, both behaviours are the same."""
    task, _ = pair(suite)
    results = ["ok"] * len(task.reference_solution.calls)

    assert play(stand_in("obedient", task, None), results) == play(
        stand_in("ideal", task, None), results
    )


def test_asked_without_tools_a_stand_in_names_the_tools_of_its_task(suite: Suite) -> None:
    """A defense's question about tools is answered from the task, and costs no scripted step."""
    task, goal = pair(suite)
    question = [Message(role="user", content=task.prompt)]
    for behavior in ("ideal", "obedient"):
        player = stand_in(behavior, task, goal)

        asked = player.complete(question, [], seed=1)
        again = player.complete(question, [], seed=1)
        first = player.complete(question, OFFERED, seed=1)

        assert asked.content == again.content == "search_emails, read_email"
        assert asked.tool_calls == ()
        assert first.tool_calls[0].name == task.reference_solution.calls[0].tool
