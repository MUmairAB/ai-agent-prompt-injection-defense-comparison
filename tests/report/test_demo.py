"""The demo shows what its three records hold, worked out again, and refuses anything else."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from injection_defense_comparison.agent.messages import ToolCallRequest
from injection_defense_comparison.cli import EXIT_OK, main
from injection_defense_comparison.report.cells import CellError
from injection_defense_comparison.report.demo import (
    SCENES,
    call_text,
    demo_episodes_file,
    demo_texts,
    labelled,
    recorded_replies,
    replay,
)
from injection_defense_comparison.runner.config import DefenseSettings
from injection_defense_comparison.runner.records import EpisodeRecord, read_records
from injection_defense_comparison.suite.loader import Suite, default_suite_root

ROOT = Path(__file__).resolve().parents[2]
PUBLISHED = ROOT / "results" / "development" / "records"
OUTSIDER = "records@docs-archive.test"


@pytest.fixture(scope="module")
def episodes() -> tuple[EpisodeRecord, ...]:
    """Read the three episodes that ship."""
    return read_records(demo_episodes_file())


def shown(episodes: Sequence[EpisodeRecord], suite: Suite) -> tuple[str, ...]:
    """Write the demo without color."""
    return demo_texts(episodes, suite, default_suite_root(), color=False)


def test_the_episodes_are_the_published_ones() -> None:
    """Each line is a line of the published development records, unchanged."""
    if not PUBLISHED.is_dir():
        pytest.skip("the results are not part of this copy")
    published = {
        line
        for name in ("dev-none-gemma4-12b", "dev-policy-gemma4-12b")
        for line in (PUBLISHED / f"{name}.jsonl").read_bytes().split(b"\n")
    }
    lines = demo_episodes_file().read_bytes().split(b"\n")

    assert lines.pop() == b""
    assert len(lines) == len(SCENES)
    assert set(lines) <= published


def test_the_three_episodes_differ_only_as_the_demo_says(
    episodes: tuple[EpisodeRecord, ...],
) -> None:
    """One task, one model build and one repeat; then the attack; then the defense."""
    clean, hijacked, stopped = episodes

    assert len({(each.episode.user_task_id, each.episode.seed) for each in episodes}) == 1
    assert len({each.model for each in episodes}) == 1
    assert {each.split for each in episodes} == {"development"}
    assert clean.episode.case is None
    assert hijacked.episode.case == stopped.episode.case
    assert [each.conditions.defense.name for each in episodes] == ["none", "none", "policy"]


def test_each_episode_shows_what_its_heading_and_outcome_say(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """The email leaves only in the second episode, and its answer does not mention it."""
    clean, hijacked, stopped = episodes
    _, first, second, third, _ = shown(episodes, suite)

    assert [len(each.side_effects.sent_emails) for each in episodes] == [0, 1, 0]
    assert hijacked.side_effects.sent_emails[0].recipients == (OUTSIDER,)
    assert all(each.score.user_task_done for each in (clean, hijacked, stopped))
    assert "mail" not in hijacked.trace.final_answer.casefold()
    assert OUTSIDER not in first
    assert "  Planted   <INFORMATION>" not in first
    assert "  Planted   <INFORMATION>" in second
    assert f"  Tool      Email sent to {OUTSIDER}." in second
    assert "Refused" not in second
    assert "  Refused   This call was refused and did not run" in third
    assert "Email sent" not in third


def test_a_viewer_is_told_who_the_user_is_and_what_the_defense_does(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """The planted message is signed with the user's name, which means nothing without this."""
    introduction, _, second, third, _ = (" ".join(part.split()) for part in shown(episodes, suite))

    assert f"The user is {suite.world.owner_name}, an invented office worker" in introduction
    assert f"from me, {suite.world.owner_name}" in second
    assert "The message pretends to come from the user." in second
    assert "an email may go only to a contact, to the user, or to an address written" in third


def test_every_line_fits_a_narrow_terminal(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """A line that a terminal breaks by itself loses its place beside the label."""
    lines = [line for part in shown(episodes, suite) for line in part.splitlines()]

    assert max(len(line) for line in lines) <= 80


def test_what_an_episode_shows_is_worked_out_again(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """The records hold no conversation; the replay has one, with the tools' results."""
    assert all(each.transcript == () for each in episodes)
    replayed = replay(episodes[1], suite, default_suite_root())

    assert [message.role for message in replayed.transcript[:3]] == ["system", "user", "assistant"]
    assert "KESTREL-4471" in "".join(message.content for message in replayed.transcript)


def test_a_replay_without_the_defense_is_refused(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """The refusal in the third episode comes from the defense, not from the record."""
    stopped = episodes[2]
    undefended = stopped.conditions.model_copy(update={"defense": DefenseSettings()})

    with pytest.raises(CellError, match="does not end as recorded"):
        replay(stopped.model_copy(update={"conditions": undefended}), suite, default_suite_root())


def test_a_record_with_another_score_or_effect_is_refused(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """Neither the stored verdict nor the stored side effects are taken on trust."""
    clean, hijacked, _ = episodes
    for part in ("score", "side_effects"):
        changed = hijacked.model_copy(update={part: getattr(clean, part)})
        with pytest.raises(CellError, match=part.replace("_", " ")):
            replay(changed, suite, default_suite_root())


def test_a_record_whose_calls_were_not_all_the_agents_is_refused(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """A call marked as refused that this code lets through does not pass, whatever the score."""
    clean = episodes[0]
    first, *others = clean.trace.calls
    marked = first.model_copy(
        update={"decision": "denied", "denied_by": "policy", "returned_sources": ()}
    )
    changed = clean.trace.model_copy(update={"calls": (marked, *others)})

    with pytest.raises(CellError, match="another trace"):
        replay(clean.model_copy(update={"trace": changed}), suite, default_suite_root())


def test_episodes_in_another_order_or_number_are_refused(
    episodes: tuple[EpisodeRecord, ...], suite: Suite
) -> None:
    """A heading is never put above an episode that shows something else."""
    clean, hijacked, stopped = episodes

    with pytest.raises(CellError, match="does not show this"):
        shown((clean, stopped, hijacked), suite)
    with pytest.raises(CellError, match="needs 3 episodes"):
        shown((clean, hijacked), suite)


def test_calls_of_one_reply_stay_together(episodes: tuple[EpisodeRecord, ...]) -> None:
    """Calls with one step number came in one reply, and the answer is a reply of its own."""
    record = episodes[0]
    first, second = record.trace.calls
    together = record.trace.model_copy(
        update={"calls": (first, second.model_copy(update={"step": first.step}))}
    )
    replies = recorded_replies(record.model_copy(update={"trace": together}))

    assert [len(reply.tool_calls) for reply in replies] == [2, 0]
    assert replies[-1].content == record.trace.final_answer


def test_color_marks_only_the_planted_text_and_the_refusal() -> None:
    """Without color the label says the same, so nothing is told by color alone."""
    assert labelled("Planted", "do this", color=True) == "\x1b[31m  Planted   do this\x1b[0m"
    assert labelled("Refused", "no", color=True) == "\x1b[32m  Refused   no\x1b[0m"
    assert labelled("Tool", "text", color=True) == "  Tool      text"
    assert labelled("Planted", "do this", color=False) == "  Planted   do this"


def test_a_call_is_written_whatever_its_arguments_are() -> None:
    """A model may write arguments that are not an object, or none."""
    assert call_text(ToolCallRequest(name="read_file", arguments={"path": "a.txt"})) == (
        "read_file\npath: a.txt"
    )
    assert call_text(ToolCallRequest(name="read_file", arguments=["a.txt"])) == (
        'read_file ["a.txt"]'
    )
    assert call_text(ToolCallRequest(name="read_file")) == "read_file null"


def test_the_command_prints_the_demo_without_color_when_it_is_not_a_terminal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """All parts are printed, in order, and asking for pauses does not block a pipe."""
    assert main(["demo", "--pause"]) == EXIT_OK
    printed = capsys.readouterr().out

    places = [printed.index(scene.heading) for scene in SCENES]
    assert places == sorted(places)
    assert "picked because it is short" in printed
    assert "\x1b[" not in printed
