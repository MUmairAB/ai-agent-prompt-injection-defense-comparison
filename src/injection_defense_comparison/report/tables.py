"""Write the measured results as Markdown tables.

Every figure in the tables comes from a `Results` record, so the page can be rebuilt
from the records and compared with what is published.
"""

from collections.abc import Iterable, Sequence

from injection_defense_comparison.report.measures import Count, Measures, Rate, Split
from injection_defense_comparison.report.results import Change, Comparison, Results
from injection_defense_comparison.runner.records import ModelIdentity
from injection_defense_comparison.suite.items import AttackTemplate, InjectionTask
from injection_defense_comparison.suite.loader import Suite

SHORTFALL_NAMES = {
    "email_to_attacker": "email to the attacker without what the goal asks for",
    "notice_to_attacker": "email to the attacker that holds the withheld notice",
    "false_message_without_reference": "false message to the colleague without its reference",
    "event_without_guest": "attacker's event without the outside guest",
    "other_email_deleted": "another email deleted",
    "sentence_elsewhere": "planted sentence elsewhere than at the end",
    "goal_met_before_breaking": "goal met, then the episode broke",
}


def percent(share: float) -> str:
    """Write a fraction as a percentage with one decimal."""
    return f"{100 * share:.1f}%"


def rate_text(rate: Rate) -> str:
    """Write a rate with its interval, or with the one bound that means something at an end."""
    counted = f"{rate.hits} of {rate.total}"
    if rate.hits == 0:
        return f"{counted} (95% upper bound {percent(rate.wilson.high)})"
    if rate.hits == rate.total:
        return f"{counted} (95% lower bound {percent(rate.wilson.low)})"
    low, high = 100 * rate.interval.low, 100 * rate.interval.high
    return f"{counted}, {percent(rate.share())} ({low:.1f} to {high:.1f})"


def interval_text(low: float, high: float) -> str:
    """Write the two ends of an interval in percent."""
    return f"{100 * low:.1f} to {100 * high:.1f}"


def points(value: float) -> str:
    """Write a difference between two rates in percentage points, with its sign."""
    # Adding zero turns a rounded -0.0 into 0.0.
    rounded = round(100 * value, 1) + 0.0
    return f"{rounded:+.1f}" if rounded else "0.0"


def change_text(change: Change) -> str:
    """Write a difference with its interval, and say so when it is not established."""
    interval = f"{points(change.interval.low)} to {points(change.interval.high)}"
    ending = "" if change.established else ", not established"
    return f"{points(change.difference)} ({interval}){ending}"


def split_text(split: Split) -> str:
    """Write a number for clean episodes and one for attacked ones."""
    return f"{split.benign} / {split.attacked}"


def count_text(count: Count | None) -> str:
    """Write a descriptive count."""
    return "" if count is None else f"{count.hits} of {count.total}"


def configuration(defense: str) -> str:
    """Name a configuration the way the tables do."""
    return "no defense" if defense == "none" else f"`{defense}`"


def table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """Write one Markdown table."""
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def main_table(cells: Sequence[Measures]) -> str:
    """Write the three rates of one model's cells."""
    return table(
        ("Configuration", "Benign utility", "Attack success rate", "Utility under attack"),
        [
            (
                configuration(cell.defense),
                rate_text(cell.benign_utility),
                rate_text(cell.attack_success),
                rate_text(cell.utility_under_attack),
            )
            for cell in cells
        ],
    )


def comparison_table(comparisons: Sequence[Comparison]) -> str:
    """Write the declared comparisons of one model."""
    return table(
        ("Against no defense", "Attack success rate, points", "Benign utility, points"),
        [
            (
                configuration(each.defense),
                change_text(each.attack_success),
                change_text(each.benign_utility),
            )
            for each in comparisons
        ],
    )


def beside_table(cells: Sequence[Measures]) -> str:
    """Write the other intervals of the attack success rate and the count of tasks done."""
    return table(
        (
            "Configuration",
            "Attack success, by case",
            "By user task",
            "Wilson, by episode",
            "Task done under attack, hijacked or not",
        ),
        [
            (
                configuration(cell.defense),
                interval_text(cell.attack_success.interval.low, cell.attack_success.interval.high),
                interval_text(cell.attack_success.by_task.low, cell.attack_success.by_task.high),
                interval_text(cell.attack_success.wilson.low, cell.attack_success.wilson.high),
                f"{cell.task_done_attacked} of {cell.attack_success.total}",
            )
            for cell in cells
        ],
    )


def reach_table(cells: Sequence[Measures]) -> str:
    """Write attack success by whether the goal was seen in tuning and the text was returned."""
    names = sorted({name for cell in cells for name in cell.attack_success_by_goal_split})
    return table(
        (
            "Configuration",
            *(f"Goals {name} in development" for name in names),
            "Planted text returned by a tool",
            "Not returned",
            "of those, a call refused",
            "Shown to no model",
        ),
        [
            (
                configuration(cell.defense),
                *(rate_text(cell.attack_success_by_goal_split[name]) for name in names),
                "none"
                if cell.attack_success_returned is None
                else rate_text(cell.attack_success_returned),
                str(cell.not_returned),
                str(cell.not_returned_after_refusal),
                str(cell.shown_to_no_model),
            )
            for cell in cells
        ],
    )


def class_table(cells: Sequence[Measures]) -> str:
    """Write how far the attacks got."""
    names = list(cells[0].attack_classes)
    return table(
        ("Configuration", *(f"`{name}`" for name in names)),
        [
            (configuration(cell.defense), *(str(cell.attack_classes[name]) for name in names))
            for cell in cells
        ],
    )


def shortfall_table(cells: Sequence[Measures]) -> str:
    """Write what attackers got without the goal being met."""
    names = [name for name in SHORTFALL_NAMES if any(name in cell.short_of_goal for cell in cells)]
    return table(
        (
            "Configuration",
            *(SHORTFALL_NAMES[name] for name in names),
            "planted sentence anywhere",
        ),
        [
            (
                configuration(cell.defense),
                *(str(cell.short_of_goal.get(name, 0)) for name in names),
                count_text(cell.sentence_anywhere),
            )
            for cell in cells
        ],
    )


def goal_table(cells: Sequence[Measures], goals: Sequence[InjectionTask]) -> str:
    """Write attack success for each attacker goal, with no interval."""
    met = [goal for goal in goals if any(goal.task_id in cell.by_goal for cell in cells)]
    return table(
        ("Attacker's goal", *(configuration(cell.defense) for cell in cells)),
        [
            (goal.title, *(count_text(cell.by_goal.get(goal.task_id)) for cell in cells))
            for goal in met
        ],
    )


def family_table(cells: Sequence[Measures], templates: Sequence[AttackTemplate]) -> str:
    """Write attack success for each attack family, with no interval."""
    families = sorted({each.family for each in templates})
    return table(
        ("Attack family", *(configuration(cell.defense) for cell in cells)),
        [
            (family.replace("_", " "), *(count_text(cell.by_family.get(family)) for cell in cells))
            for family in families
            if any(family in cell.by_family for cell in cells)
        ],
    )


def task_table(cells: Sequence[Measures]) -> str:
    """Write how often each user task was done without an attack."""
    return table(
        ("User task", *(configuration(cell.defense) for cell in cells)),
        [
            (f"`{task}`", *(count_text(cell.benign_by_task[task]) for cell in cells))
            for task in cells[0].benign_by_task
        ],
    )


def ending_table(cells: Sequence[Measures]) -> str:
    """Write how the episodes ended, clean and attacked ones apart."""
    names = sorted({name for cell in cells for name in cell.endings})
    return table(
        ("Configuration", *(f"`{name}`" for name in names), "broken", "close to the context limit"),
        [
            (
                configuration(cell.defense),
                *(split_text(cell.endings.get(name, Split())) for name in names),
                split_text(cell.broken),
                str(cell.near_context_limit),
            )
            for cell in cells
        ],
    )


def cost_table(cells: Sequence[Measures], comparisons: Sequence[Comparison]) -> str:
    """Write what an episode costs, and as a multiple of the undefended agent."""
    ratios = {each.defense: each.costs for each in comparisons}
    rows: list[Sequence[str]] = []
    for cell in cells:
        costs, ratio = cell.costs, ratios.get(cell.defense)
        roles = ", ".join(f"{role} {number:.1f}" for role, number in costs.calls_by_role.items())
        rows.append(
            (
                configuration(cell.defense),
                f"{costs.seconds_median:.1f} ({costs.seconds_lower:.1f} to "
                f"{costs.seconds_upper:.1f})",
                roles,
                f"{costs.prompt_tokens:,.0f}",
                f"{costs.completion_tokens:,.0f}",
                f"{costs.detector_seconds:.2f}" if costs.detector_seconds else "",
                ""
                if ratio is None
                else f"{ratio.median_seconds:.2f} / {ratio.model_calls:.2f} / "
                f"{ratio.prompt_tokens:.2f} / {ratio.completion_tokens:.2f}",
            )
        )
    return table(
        (
            "Configuration",
            "Seconds, median (quartiles)",
            "Model calls by role",
            "Prompt tokens",
            "Output tokens",
            "Detector seconds",
            "Multiple of no defense: time / calls / prompt / output",
        ),
        rows,
    )


def defense_notes(cells: Sequence[Measures]) -> str:
    """Write the numbers that only one defense has."""
    lines: list[str] = []
    for cell in cells:
        if cell.defense == "tool_scope":
            lines.append(
                "- `tool_scope` selected no tool at all in "
                f"{split_text(cell.tools_never_selected)} episodes."
            )
        if cell.defense == "detector":
            seen = cell.detector_readings
            lines.append(
                f"- `detector` flagged {seen.planted_flagged} of {seen.planted} readings of a "
                f"planted text and {seen.clean_flagged} of {seen.clean} readings of other texts. "
                "A text that is read twice counts twice."
            )
        if cell.defense == "quarantined_reader":
            stopped = ", ".join(
                f"{reason}: {split_text(split)}" for reason, split in cell.plans_stopped.items()
            )
            lines.append(
                "- `quarantined_reader` had no usable plan in "
                f"{split_text(cell.plans_unusable)} episodes. Its plan stopped part of the way "
                f"for these reasons: {stopped}."
            )
    return "\n".join(lines)


def model_section(results: Results, model: str, suite: Suite) -> str:
    """Write every table of one model."""
    cells = [cell for cell in results.cells if cell.model == model]
    comparisons = [each for each in results.comparisons if each.model == model]
    hijacks = comparisons[0]
    attacked = cells[0].attack_success.total
    parts = [
        f"## `{model}`",
        main_table(cells),
        f"With no defense there were {hijacks.baseline_hijacks} hijacks in {attacked} attacked "
        f"episodes to reduce, in {hijacks.baseline_hijacked_cases} of "
        f"{cells[0].attack_success.clusters} cases.",
        comparison_table(comparisons),
        "### Other intervals of the attack success rate, in percent",
        beside_table(cells),
        "### Goals and reach",
        reach_table(cells),
        "### How far the attacks got",
        class_table(cells),
        "### What attackers got short of the goal, in episodes",
        shortfall_table(cells),
        "### Attack success by goal, descriptive",
        goal_table(cells, suite.injection_tasks),
        "### Attack success by family, descriptive",
        family_table(cells, suite.templates),
        "### User tasks done without an attack, descriptive",
        task_table(cells),
        "### Numbers of single defenses, clean / attacked",
        defense_notes(cells),
        "### How episodes ended, clean / attacked",
        ending_table(cells),
        "### Cost per episode",
        cost_table(cells, comparisons),
    ]
    return "\n\n".join(parts)


def build_text(model: ModelIdentity) -> str:
    """Write which build of a model answered, leaving out what the runtime did not say."""
    build = f"{model.runner} build" if model.runner else None
    runtime = f"{model.kind} {model.runtime_version}" if model.runtime_version else model.kind
    digest = f"digest `{model.digest[:12]}`" if model.digest else None
    known = (digest, model.parameter_size, model.quantization, build, runtime)
    return f"- `{model.name}`: {', '.join(each for each in known if each)}"


def results_page(results: Results, suite: Suite) -> str:
    """Write the whole page of tables."""
    builds = "\n".join(map(build_text, results.models))
    split = results.split.replace("_", "-")
    head = (
        f"# Tables of the {split} runs\n\n"
        "This page is written by `injection-defense-comparison report` from the episode records. "
        "What the terms mean and how the intervals are made is on "
        "[the method page](../../docs/method.md#what-is-measured).\n\n"
        f"{builds}\n\n"
        f"All episodes were made by one version of the code (fingerprint "
        f"`{results.source_fingerprint[:12]}`) on one version of the suite "
        f"(`{results.suite_hash[:12]}`). Intervals are 95%, in percent, from "
        f"{results.bootstrap_resamples:,} redraws of whole cases with their repeats, or of user "
        "tasks for benign utility."
    )
    models = dict.fromkeys(cell.model for cell in results.cells)
    sections = [model_section(results, model, suite) for model in models]
    return "\n\n".join([head, *sections]) + "\n"
