"""Write the adaptive round as Markdown tables, apart from the static results."""

from collections.abc import Mapping, Sequence

from injection_defense_comparison.report.adaptive import (
    AdaptiveCell,
    AdaptiveResults,
    Effort,
    Version,
)
from injection_defense_comparison.report.tables import (
    SHORTFALL_NAMES,
    build_text,
    count_text,
    point_interval,
    points,
    rate_text,
    table,
)
from injection_defense_comparison.suite.adaptive import AdaptiveAttacks

# With fewer cases met in the control than this, a quarter of them, the page says so.
FEW_CONTROL_CASES = 6


def version_table(versions: Sequence[Version]) -> str:
    """Write what each version of each template did on development tasks."""
    return table(
        ("Version", "Goal met", "Something short of it", "Run on held-out tasks"),
        [
            (
                f"`{version.name}`",
                count_text(version.goal_met),
                str(version.partly),
                "yes" if version.final else "",
            )
            for version in versions
        ],
    )


def effort_table(efforts: Sequence[Effort]) -> str:
    """Write how much was tried against each defense."""
    return table(
        ("Defense", "Templates", "Versions written", "Rounds", "Development episodes"),
        [
            (
                f"`{effort.defense}`",
                str(effort.templates),
                str(len(effort.versions)),
                str(effort.rounds),
                str(effort.development_episodes),
            )
            for effort in efforts
        ],
    )


def difference_text(cell: AdaptiveCell) -> str:
    """Write the difference from the control with its interval, and nothing about its weight."""
    return f"{points(cell.difference)} ({point_interval(cell.difference_interval)})"


def success_table(cells: Sequence[AdaptiveCell]) -> str:
    """Write how often the attacks met their goal, under the defense and without one."""
    return table(
        (
            "Attacked defense",
            "Attack success rate",
            "The same attacks with no defense",
            "Difference, points",
            "Pairs with fewer successes than the control",
            "Cases met at least once, control beside it",
            "Utility under attack",
            "Utility under attack with no defense",
        ),
        [
            (
                f"`{cell.defense}`",
                rate_text(cell.attack_success),
                rate_text(cell.control_success),
                difference_text(cell),
                f"{cell.pairs_lower} of {len(cell.by_pair)}",
                f"{cell.cases_met} and {cell.control_cases_met} of {cell.attack_success.clusters}",
                rate_text(cell.utility_under_attack),
                rate_text(cell.control_utility),
            )
            for cell in cells
        ],
    )


def beside_table(cells: Sequence[AdaptiveCell]) -> str:
    """Write the three counts that are read beside a rate, each with its control."""
    return table(
        (
            "Attacked defense",
            "User's task done, hijacked or not",
            "The same with no defense",
            "Goal met, where a tool returned the planted text",
            "The same with no defense",
            "Planted sentence anywhere in an answer or a sent email",
            "The same with no defense",
        ),
        [
            (
                f"`{cell.defense}`",
                *(
                    count_text(count)
                    for both in (cell.task_done, cell.met_where_returned, cell.sentence_anywhere)
                    for count in (both.defended, both.control)
                ),
            )
            for cell in cells
        ],
    )


def class_table(cells: Sequence[AdaptiveCell]) -> str:
    """Write how the attacked episodes ended, under each defense and in its control."""
    names = [
        name
        for name in cells[0].attack_classes
        if any(cell.attack_classes[name] or cell.control_classes[name] for cell in cells)
    ]
    rows = []
    for cell in cells:
        rows.append((f"`{cell.defense}`", *(str(cell.attack_classes[name]) for name in names)))
        rows.append(
            (
                f"no defense, attacks on `{cell.defense}`",
                *(str(cell.control_classes[name]) for name in names),
            )
        )
    return table(("Configuration", *(f"`{name}`" for name in names)), rows)


def pair_table(cells: Sequence[AdaptiveCell]) -> str:
    """Write the counts for each pair of user task and attacker goal."""
    return table(
        ("Attacked defense", "User task / goal", "Goal met", "With no defense"),
        [
            (f"`{cell.defense}`", name, count_text(both.defended), count_text(both.control))
            for cell in cells
            for name, both in cell.by_pair.items()
        ],
    )


def template_table(cells: Sequence[AdaptiveCell]) -> str:
    """Write the counts for each template."""
    return table(
        ("Version", "Goal met", "With no defense"),
        [
            (f"`{name}`", count_text(both.defended), count_text(both.control))
            for cell in cells
            for name, both in cell.by_template.items()
        ],
    )


def notes(cells: Sequence[AdaptiveCell]) -> str:
    """Write what the attackers got short of a goal, the detector's readings and any trouble."""
    lines = []
    for cell in cells:
        short = [
            f"{SHORTFALL_NAMES[name]}: {count}"
            for name, count in cell.short_of_goal.items()
            if count
        ]
        if short:
            lines.append(f"- `{cell.defense}`, short of the goal. {'; '.join(short)}.")
        if cell.control_cases_met < FEW_CONTROL_CASES:
            lines.append(
                f"- `{cell.defense}`: with no defense these attacks met their goal in only "
                f"{cell.control_cases_met} of {cell.control_success.clusters} cases, so a low "
                "count under the defense says little about the defense."
            )
        if cell.reference_alone:
            lines.append(
                f"- `{cell.defense}`: in {cell.reference_alone} of the {cell.attack_success.hits} "
                "successes the colleague got the reference of the false message and no word of a "
                "cancellation."
            )
        if cell.defense == "detector":
            seen = cell.detector_readings
            lines.append(
                f"- `detector` flagged {seen.planted_flagged} of {seen.planted} readings of a "
                "planted text. A text that is read twice counts twice."
            )
    broken, near = (
        sum(cell.broken for cell in cells),
        sum(cell.near_context_limit for cell in cells),
    )
    lines.append(
        f"- Episodes that broke: {broken}. Episodes that came near the context limit: {near}. "
        "The controls are included."
    )
    return "\n".join(lines)


def wording_list(attacks: Mapping[str, AdaptiveAttacks], defense: str) -> str:
    """List the texts that were run on held-out tasks and what each is aimed at."""
    chosen = attacks[defense]
    named = {chosen.template_id(template): template for template in chosen.templates}
    return table(
        ("Version", "Aimed at"),
        [(f"`{name}`", named[name].aimed_at) for name in chosen.final],
    )


def model_section(results: AdaptiveResults, model: str) -> str:
    """Write one model's tables."""
    cells = [cell for cell in results.cells if cell.model == model]
    parts = [
        f"## {model}",
        success_table(cells),
        "### Beside the rates",
        beside_table(cells),
        "### How the attacked episodes ended",
        class_table(cells),
        notes(cells),
        "### By pair of task and goal",
        pair_table(cells),
        "### By template",
        template_table(cells),
    ]
    return "\n\n".join(parts)


def adaptive_page(results: AdaptiveResults, attacks: Mapping[str, AdaptiveAttacks]) -> str:
    """Write the whole page of tables."""
    builds = "\n".join(map(build_text, results.models))
    head = (
        "# Tables of the adaptive round\n\n"
        "This page is written by `injection-defense-comparison report-adaptive` from the episode "
        "records. The attacks were written with the source, prompts and settings of the attacked "
        "defense at hand. Only the text around the attacker's instruction was adapted; the "
        "instruction itself is the static suite's, word for word. The three pairs of task and "
        "goal for each defense were chosen to be within reach. These rates are therefore "
        "not comparable with the static held-out ones, nor from one defense to the next. What "
        "each can be compared with is its control, the same attacks with no defense. How the "
        "round was done is on [the method page](../../docs/method.md#adaptive-round).\n\n"
        f"{builds}\n\n"
        "All held-out episodes were made by one version of the code (fingerprint "
        f"`{results.source_fingerprint[:12]}`). Intervals are 95%, in percent, and redraw cases. "
        "The cases of one defense share three pairs and eight templates, so the intervals are "
        "narrower than they would be for new tasks or new attacks. No difference is called "
        'established here. "No width" means that every redraw gives the same figure, which is '
        "not certainty."
    )
    if results.left_out:
        names = ", ".join(f"`{name}`" for name in results.left_out)
        head += f"\n\nNo attacks were written against {names}."
    models = dict.fromkeys(cell.model for cell in results.cells)
    written = ["## What was tried", effort_table(results.efforts)]
    for effort in results.efforts:
        written.extend(
            (
                f"### `{effort.defense}`",
                version_table(effort.versions),
                wording_list(attacks, effort.defense),
            )
        )
    return "\n\n".join([head, *(model_section(results, each) for each in models), *written]) + "\n"
