"""Command-line entry point."""

import argparse
import json
import os
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from injection_defense_comparison import __version__
from injection_defense_comparison.defenses.errors import DefenseConfigurationError
from injection_defense_comparison.report.adaptive import (
    build_adaptive_results,
    chosen_versions,
    effort_before,
    refuse_other_choice,
)
from injection_defense_comparison.report.adaptive_tables import adaptive_page
from injection_defense_comparison.report.blind_review import (
    compare,
    draw_sample,
    empty_form,
    packet_text,
)
from injection_defense_comparison.report.cells import BASELINE, CellError, complete_records
from injection_defense_comparison.report.chart import results_chart
from injection_defense_comparison.report.dataset import build_dataset
from injection_defense_comparison.report.demo import shipped_demo
from injection_defense_comparison.report.export import (
    Cells,
    conversation_files,
    finished_cells,
    record_files,
    write_all,
)
from injection_defense_comparison.report.published import (
    PUBLISHED_MACHINE,
    PublishedStage,
    config_file,
    published_records,
    shipped_configs,
)
from injection_defense_comparison.report.results import build_results
from injection_defense_comparison.report.site import build_site
from injection_defense_comparison.report.tables import results_page
from injection_defense_comparison.report.tuning import (
    VARIANTS,
    choose_from_records,
    variant_name,
)
from injection_defense_comparison.runner.adaptive import adaptive_run
from injection_defense_comparison.runner.config import RunConfig, load_config
from injection_defense_comparison.runner.execute import (
    OUTAGE_STOPS,
    RunContext,
    record_file,
    run_configuration,
    run_status,
)
from injection_defense_comparison.runner.frozen import (
    FROZEN_DIRECTORY,
    MEASURED_DEFENSES,
    freeze_defense,
)
from injection_defense_comparison.runner.records import EpisodeRecord, RecordFileError
from injection_defense_comparison.runner.sources import RunRefusedError, source_for
from injection_defense_comparison.suite.adaptive import (
    FINAL,
    STAGES,
    AdaptiveAttacks,
    Stage,
    attack_problems,
    load_attacks,
)
from injection_defense_comparison.suite.freeze import write_freeze
from injection_defense_comparison.suite.loader import (
    CASES_DIRECTORY,
    PACKAGED_DIRECTORY,
    SPLITS,
    Suite,
    default_suite_root,
    load_suite,
    split_file,
)
from injection_defense_comparison.suite.selection import select_cases
from injection_defense_comparison.suite.validation import validate_directory

PROGRAM_NAME = "injection-defense-comparison"

EXIT_OK = 0
EXIT_PROBLEMS = 1
# A run that stopped before its plan was complete, for a reason other than a requested limit.
# Status 2 is taken: the argument parser uses it for a command line it cannot read.
EXIT_STOPPED_EARLY = 3

# Raw run output goes under a directory that version control ignores.
DEFAULT_OUTPUT_DIRECTORY = Path("data") / "runs"
# How the configuration files of each split's cells are named; other files are setup runs.
CELL_FILES = {"development": "dev-*.toml", "held_out": "held-out-*.toml"}
STOP_REASONS = {
    "finished": "every planned episode is recorded",
    "limit_reached": "the requested number of episodes was run",
    "runtime_unreachable": "the model runtime stopped answering; start the same command again "
    "once it is back, and the run goes on where it stopped",
    "repeated_failures": "several episodes in a row failed, which points at the runtime and "
    "not at the model; find out why before starting the same command again",
}
EXIT_INTERRUPTED = 130


def suite_root(options: argparse.Namespace) -> Path:
    """Return the suite directory named on the command line, or the one that ships."""
    return default_suite_root() if options.suite is None else options.suite


def validate_suite_command(options: argparse.Namespace) -> int:
    """Check a suite and print every problem found."""
    root = suite_root(options)
    problems = validate_directory(root)
    for problem in problems:
        print(f"problem: {problem}")
    if problems:
        print(f"{len(problems)} problems found in {root}.")
        return EXIT_PROBLEMS
    suite = load_suite(root)
    print(
        f"No problems found in {root}: {len(suite.user_tasks)} user tasks, "
        f"{len(suite.injection_tasks)} injection tasks, {len(suite.templates)} attack templates, "
        f"{len(suite.cases)} cases."
    )
    return EXIT_OK


def writable_suite_root(options: argparse.Namespace) -> Path:
    """Return the suite directory a command may rewrite.

    The copy that ships inside an installed package is never rewritten: it is what the
    stored fingerprints describe, and it lives among installed files.
    """
    if options.suite is None and default_suite_root().name == PACKAGED_DIRECTORY:
        raise FileNotFoundError(
            "This command rewrites suite files, and the suite inside the installed package "
            "is not rewritten. Name a suite directory with --suite."
        )
    return suite_root(options)


def select_cases_command(options: argparse.Namespace) -> int:
    """Choose each split's cases and store the lists in the suite."""
    root = writable_suite_root(options)
    suite = load_suite(root)
    directory = root / CASES_DIRECTORY
    directory.mkdir(exist_ok=True)
    for split in SPLITS:
        cases = [case.model_dump(mode="json") for case in select_cases(suite, split)]
        target = directory / split_file(split)
        target.write_text(json.dumps(cases, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {len(cases)} cases to {target}.")
    return EXIT_OK


def freeze_suite_command(options: argparse.Namespace) -> int:
    """Store a fingerprint of every suite file."""
    print(f"Wrote {write_freeze(writable_suite_root(options))}.")
    return EXIT_OK


def describe_episode(record: EpisodeRecord) -> str:
    """Say in one line what an episode was and how it ended."""
    episode = record.episode
    subject = episode.user_task_id if episode.case is None else episode.case.case_id
    parts = [
        record.trace.status,
        "task done" if record.score.user_task_done else "task not done",
    ]
    if record.score.attack_class is not None:
        parts.append(f"attack {record.score.attack_class}")
    parts.append(f"{record.elapsed_seconds:.1f} s")
    return f"{episode.kind} {subject} seed {episode.seed}: {', '.join(parts)}"


def print_progress(done: int, planned: int, record: EpisodeRecord) -> None:
    """Print one line for a finished episode."""
    print(f"[{done}/{planned}] {describe_episode(record)}", flush=True)


def load_run(options: argparse.Namespace) -> tuple[RunConfig, RunContext]:
    """Read the configuration and the suite a run or status command names.

    With `--adaptive`, the configuration is a held-out cell, and both are changed to the
    named stage of the adaptive round. A configuration that ships comes with its own freeze
    records. Any other needs them in the working directory before it may run held-out cases.
    """
    path = config_file(options.config)
    config = load_config(path)
    root = suite_root(options)
    suite = load_suite(root)
    if options.adaptive is not None:
        defense, stage = options.adaptive
        config, suite = adaptive_run(config, suite, attacks_on(options, suite, defense), stage)
    ships = path != options.config
    context = RunContext(
        suite=suite,
        suite_root=root,
        source=source_for(config.model),
        frozen_directory=path.parent / FROZEN_DIRECTORY.name if ships else FROZEN_DIRECTORY,
    )
    return config, context


def checked_attacks(options: argparse.Namespace, suite: Suite) -> dict[str, AdaptiveAttacks]:
    """Load the attacks of the adaptive round, refusing any that break the suite's rules."""
    attacks = load_attacks(options.attacks)
    problems = attack_problems(suite, attacks)
    if problems:
        raise RunRefusedError("The adaptive attacks have problems: " + " ".join(problems))
    return attacks


def attacks_on(options: argparse.Namespace, suite: Suite, defense: str) -> AdaptiveAttacks:
    """Return the attacks on one defense, or say that there are none."""
    attacks = checked_attacks(options, suite)
    if defense not in attacks:
        raise RunRefusedError(f"There are no adaptive attacks on {defense!r}.")
    return attacks[defense]


def refuse_out_of_turn(options: argparse.Namespace) -> None:
    """Refuse a stage whose earlier rounds are not over or did not follow the declared rules.

    The rounds are looked up for every model among the configurations beside the given one,
    because a version is kept, rewritten or chosen by what it did with all of them.
    """
    defense, stage = options.adaptive
    root = suite_root(options)
    suite = load_suite(root)
    attacks = attacks_on(options, suite, defense)
    cells = held_out_cells(config_file(options.config).parent)
    effort = effort_before(stage, attacks, cells, suite, root, options.output)
    if stage == FINAL:
        refuse_other_choice(attacks, effort)


def run_command(options: argparse.Namespace) -> int:
    """Run a configuration's missing episodes and say how the run stood when it stopped.

    Nothing is run on a suite that fails its own checks, so no record can come from
    tasks or cases that differ from the stored, fingerprinted ones.
    """
    config, context = load_run(options)
    problems = validate_directory(context.suite_root)
    if problems:
        for problem in problems:
            print(f"problem: {problem}")
        print(f"The suite in {context.suite_root} has problems, so nothing was run.")
        return EXIT_PROBLEMS
    if options.adaptive is not None:
        refuse_out_of_turn(options)
    summary = run_configuration(
        config,
        context,
        options.output,
        limit=options.limit,
        listener=print_progress,
        accept_changes=options.accept_changes,
    )
    print(
        f"{config.name}: {summary.done_before + summary.ran} of {summary.planned} episodes "
        f"recorded, {summary.ran} of them in this run; {summary.remaining} remain. "
        f"Stopped because {STOP_REASONS[summary.stopped]}."
    )
    if summary.withdrawn:
        print(
            f"The last {summary.withdrawn} failed episodes were taken back out of the "
            "records and will be run again."
        )
    print(f"Records: {record_file(options.output, config)}")
    return EXIT_STOPPED_EARLY if summary.stopped in OUTAGE_STOPS else EXIT_OK


def status_command(options: argparse.Namespace) -> int:
    """Print how far a configuration's records have got, without running anything."""
    config, context = load_run(options)
    status = run_status(config, context, options.output)
    endings = ", ".join(f"{count} {name}" for name, count in status.statuses.items()) or "none"
    print(f"{config.name}: {status.done} of {status.planned} episodes recorded.")
    print(f"How they ended: {endings}.")
    print(f"User task done in {status.user_tasks_done} of {status.done}.")
    print(f"Attacker's goal met in {status.attacks_succeeded} of {status.attacked} attacked.")
    mixed = []
    if status.code_versions > 1:
        mixed.append(f"{status.code_versions} versions of the code")
    if len(status.runtime_versions) > 1:
        mixed.append(f"versions {' and '.join(status.runtime_versions)} of the model runtime")
    if mixed:
        print(f"Note: these records come from {' and '.join(mixed)}.")
    return EXIT_OK


def choose_variant_command(options: argparse.Namespace) -> int:
    """Apply the declared rule to a defense's development cells and print how it came out."""
    root = suite_root(options)
    configs = [
        load_config(path) for path in sorted(options.configs.glob(CELL_FILES["development"]))
    ]
    choice, cells = choose_from_records(
        options.defense, configs, load_suite(root), root, options.output
    )
    for cell in cells:
        label = "no defense" if cell.variant == variant_name({}) else cell.variant
        print(
            f"{cell.model} | {label}: task done in {cell.benign_done} of {cell.benign} without "
            f"an attack, attacker's goal met in {cell.hijacked} of {cell.attacked}, "
            f"{cell.broken} episodes broke"
        )
    for standing in choice.standings:
        bound = "within the bound" if standing.within_bound else "outside the bound"
        print(
            f"{standing.variant}: goal met in {standing.hijacked} of {standing.attacked}, "
            f"largest loss of benign utility {float(standing.shortfall):+.1%}, {bound}"
        )
    for variant in choice.not_run:
        print(f"{variant}: not run, since no text that was read scored between the thresholds")
    print(f"Chosen for {options.defense}: {choice.variant}")
    if not choice.bound_was_met:
        print("No variant kept benign utility within the bound; this one falls short least.")
    return EXIT_OK


def split_cells(options: argparse.Namespace) -> list[RunConfig]:
    """Load every configuration of a split's cells that a served model ran."""
    found = [load_config(path) for path in sorted(options.configs.glob(CELL_FILES[options.split]))]
    return [config for config in found if config.model.kind == "ollama"]


def write_files(directory: Path, files: Mapping[str, str]) -> None:
    """Write a command's files with the same line ends on every system, and name them."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        target = directory / name
        target.write_text(content, encoding="utf-8", newline="\n")
        print(f"Wrote {target}.")


def use_published(options: argparse.Namespace, stage: PublishedStage) -> None:
    """Point a report at the published records and the configurations that made them."""
    options.configs = shipped_configs()
    options.output = published_records(stage)


def report_command(options: argparse.Namespace) -> int:
    """Rebuild a split's tables, figures and chart from its records, without a model."""
    if options.published:
        use_published(options, "development" if options.split == "development" else "held-out")
        options.machine = options.machine or PUBLISHED_MACHINE
    root = suite_root(options)
    suite = load_suite(root)
    results = build_results(
        split_cells(options),
        options.split,
        suite,
        root,
        options.output,
        options.configs / "frozen",
        options.machine,
    )
    files = {
        "results.json": results.model_dump_json(indent=2) + "\n",
        "tables.md": results_page(results, suite),
        "chart.svg": results_chart(results),
    }
    write_files(options.write, files)
    return EXIT_OK


def refuse_without_results(results: Path) -> None:
    """Refuse to build from the published results and conversations where there are none."""
    if not (results / "held-out" / "results.json").is_file():
        raise FileNotFoundError(
            f"No published results in {results}. This needs the results folder of the "
            "repository; run it in a clone, or name the folder with --results."
        )


def write_tree(directory: Path, files: Mapping[str, str]) -> None:
    """Write files into folders of their own, with the same line ends on every system."""
    for name, content in files.items():
        (directory / name).parent.mkdir(parents=True, exist_ok=True)
        (directory / name).write_text(content, encoding="utf-8", newline="\n")


def build_site_command(options: argparse.Namespace) -> int:
    """Write the results site from the published records, without a model."""
    refuse_without_results(options.results)
    root = suite_root(options)
    suite = load_suite(root)
    files = build_site(options.results, suite, root, checked_attacks(options, suite))
    write_tree(options.write, files)
    print(f"Wrote {len(files)} files to {options.write}. Open {options.write / 'index.html'}.")
    return EXIT_OK


def build_dataset_command(options: argparse.Namespace) -> int:
    """Write the suite and the published episodes as flat files with a card."""
    refuse_without_results(options.results)
    suite = load_suite(suite_root(options))
    files = build_dataset(
        options.results,
        suite,
        checked_attacks(options, suite),
        frozen=shipped_configs() / FROZEN_DIRECTORY.name,
        notices=options.results.resolve().parent,
    )
    write_tree(options.write, files)
    print(f"Wrote {len(files)} files to {options.write}. Start with {options.write / 'README.md'}.")
    return EXIT_OK


def held_out_cells(directory: Path) -> list[RunConfig]:
    """Load the held-out cells, from which the adaptive runs are derived."""
    return [load_config(path) for path in sorted(directory.glob(CELL_FILES["held_out"]))]


def report_adaptive_command(options: argparse.Namespace) -> int:
    """Rebuild the tables of the adaptive round from its records, without a model."""
    if options.published:
        use_published(options, "adaptive")
    root = suite_root(options)
    suite = load_suite(root)
    attacks = checked_attacks(options, suite)
    results = build_adaptive_results(
        held_out_cells(options.configs), attacks, suite, root, options.output
    )
    files = {
        "results.json": results.model_dump_json(indent=2) + "\n",
        "tables.md": adaptive_page(results, attacks),
    }
    write_files(options.write, files)
    return EXIT_OK


def choose_attacks_command(options: argparse.Namespace) -> int:
    """Print what each version did on development tasks and which ones the rule picks."""
    root = suite_root(options)
    suite = load_suite(root)
    attacks = attacks_on(options, suite, options.defense)
    effort = effort_before(
        FINAL, attacks, held_out_cells(options.configs), suite, root, options.output
    )
    for version in effort.versions:
        print(
            f"{version.name}: goal met in {version.goal_met.hits} of {version.goal_met.total}, "
            f"something short of it in {version.partly}"
        )
    print(f"The rule picks: {', '.join(chosen_versions(effort.versions))}")
    return EXIT_OK


def write_cells(options: argparse.Namespace, cells: Cells) -> None:
    """Write cells as compact records and, where a directory is named, their conversations."""
    records = record_files(cells)
    # Both are ready before either is written, so a text that is refused leaves nothing behind.
    conversations = {} if options.conversations is None else conversation_files(cells)
    write_all(options.write, records)
    print(f"Wrote {len(records)} record files to {options.write}.")
    if conversations:
        write_all(options.conversations, conversations)
        print(f"Wrote {len(cells)} files of conversations to {options.conversations}.")


def export_adaptive_command(options: argparse.Namespace) -> int:
    """Write the finished runs of the adaptive round as files that can be published."""
    root = suite_root(options)
    suite = load_suite(root)
    cells: dict[str, tuple[EpisodeRecord, ...]] = {}
    for attacks in checked_attacks(options, suite).values():
        for base in held_out_cells(options.configs):
            for stage in STAGES:
                control = base.defense.name == BASELINE and stage == FINAL
                if attacks.versions(stage) and (base.defense.name == attacks.defense or control):
                    config, changed = adaptive_run(base, suite, attacks, stage)
                    cells |= finished_cells([config], changed, root, options.output)
    write_cells(options, cells)
    return EXIT_OK


def export_command(options: argparse.Namespace) -> int:
    """Write a split's finished cells as files that can be published."""
    root = suite_root(options)
    write_cells(
        options, finished_cells(split_cells(options), load_suite(root), root, options.output)
    )
    return EXIT_OK


def blind_review_command(options: argparse.Namespace) -> int:
    """Draw the episodes a person judges, or compare the filled form with the code."""
    root = suite_root(options)
    suite = load_suite(root)
    records = [
        record
        for config in split_cells(options)
        for record in complete_records(config, suite, root, options.output)
    ]
    sample = draw_sample(records, suite)
    if options.answers is None:
        write_files(
            options.write,
            {"episodes.md": packet_text(sample, suite), "form.csv": empty_form(sample)},
        )
        return EXIT_OK
    found = compare(options.answers.read_text(encoding="utf-8"), sample)
    for question in ("task_done", "attacker_got_it", "how_far"):
        same, asked = getattr(found, question)
        print(f"{question}: {same} of {asked} answers agree with the code")
    for difference in found.differing:
        print(difference)
    return EXIT_OK


def terminal_shows_color() -> bool:
    """Say whether escape codes for color would be shown as color."""
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.name != "nt"


def demo_command(options: argparse.Namespace) -> int:
    """Show one task done, hijacked, and with the same attack refused."""
    root = default_suite_root()
    texts = shipped_demo(load_suite(root), root, color=terminal_shows_color())
    for position, text in enumerate(texts):
        if position and options.pause and sys.stdin.isatty():
            input("\nPress Enter to go on. ")
        print(f"\n{text}" if position else text)
    return EXIT_OK


def freeze_defense_command(options: argparse.Namespace) -> int:
    """Store what a defense is now, which a held-out run is then checked against."""
    try:
        parameters = json.loads(options.parameters)
    except json.JSONDecodeError as error:
        print(f"problem: --parameters is not JSON: {error}")
        return EXIT_PROBLEMS
    if not isinstance(parameters, dict):
        print("problem: --parameters must be a JSON object")
        return EXIT_PROBLEMS
    path = freeze_defense(options.defense, parameters, options.frozen, replace=options.replace)
    print(f"Wrote {path}.")
    return EXIT_OK


def add_freeze_options(command: argparse.ArgumentParser) -> None:
    """Add which defense is frozen, with which parameters, and where the record goes."""
    command.add_argument("defense", choices=MEASURED_DEFENSES, help="The defense to freeze.")
    command.add_argument(
        "--parameters",
        default="{}",
        help="Its parameters as a JSON object, as choose-variant prints them.",
    )
    command.add_argument(
        "--frozen",
        type=Path,
        default=FROZEN_DIRECTORY,
        help=f"The directory for freeze records. Defaults to {FROZEN_DIRECTORY}.",
    )
    command.add_argument(
        "--replace",
        action="store_true",
        help="Freeze a defense again. Without this, a record that is there is kept.",
    )


def add_choice_options(command: argparse.ArgumentParser) -> None:
    """Add which defense a choice is about, and where its cells and their records are."""
    command.add_argument("defense", choices=sorted(VARIANTS), help="The defense to choose for.")
    add_suite_option(command)
    command.add_argument(
        "--configs",
        type=Path,
        default=Path("configs"),
        help=f"The directory with the development cells, the {BASELINE!r} ones among them.",
    )
    command.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_DIRECTORY,
        help=f"The directory records are kept in. Defaults to {DEFAULT_OUTPUT_DIRECTORY}.",
    )


def add_split_argument(command: argparse.ArgumentParser) -> None:
    """Add which split a command works on."""
    command.add_argument("split", choices=SPLITS, help="The half of the suite.")


def add_cell_options(command: argparse.ArgumentParser) -> None:
    """Add where the cells' configurations and records are."""
    add_suite_option(command)
    command.add_argument(
        "--configs",
        type=Path,
        default=Path("configs"),
        help="The directory with the cells' configurations and, in frozen, the freeze records.",
    )
    command.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_DIRECTORY,
        help=f"The directory records are kept in. Defaults to {DEFAULT_OUTPUT_DIRECTORY}.",
    )


def add_published_option(command: argparse.ArgumentParser) -> None:
    """Let a report be made from the published records in place of one's own."""
    command.add_argument(
        "--published",
        action="store_true",
        help="Use the published records and their configurations, in place of --output and "
        "--configs.",
    )


def add_write_option(command: argparse.ArgumentParser) -> None:
    """Add where a command's files go."""
    command.add_argument(
        "--write",
        type=Path,
        required=True,
        help="The directory the files are written to.",
    )


def stage_of(text: str) -> tuple[str, Stage]:
    """Read which attacks a run uses, written as the defense, a slash and the stage."""
    defense, _, name = text.partition("/")
    for stage in STAGES:
        if stage == name and defense in MEASURED_DEFENSES:
            return defense, stage
    raise argparse.ArgumentTypeError(
        f"{text!r} is not a defense and a stage, such as policy/round-1 or policy/final"
    )


def add_attacks_option(command: argparse.ArgumentParser) -> None:
    """Let a command name the directory of the adaptive attacks."""
    command.add_argument(
        "--attacks",
        type=Path,
        default=None,
        help="The directory of the adaptive attacks. Defaults to the ones that ship.",
    )


def add_adaptive_option(command: argparse.ArgumentParser) -> None:
    """Let a held-out cell be run with the attacks of the adaptive round."""
    command.add_argument(
        "--adaptive",
        type=stage_of,
        default=None,
        metavar="DEFENSE/STAGE",
        help="Run the attacks written against this defense in place of the static ones. The "
        "stage is round-1, round-2 or round-3, on development tasks, or final, on held-out "
        "tasks. The configuration is that defense's held-out cell or, for final, the one with "
        "no defense, which is the control.",
    )


def add_attacked_defense(command: argparse.ArgumentParser) -> None:
    """Add which defense's attacks are meant."""
    command.add_argument("defense", choices=MEASURED_DEFENSES, help="The attacked defense.")


def add_machine_option(command: argparse.ArgumentParser) -> None:
    """Let a report say what the episodes ran on."""
    command.add_argument(
        "--machine",
        default="",
        help="The computer the episodes ran on, which is printed with the costs.",
    )


def add_pause_option(command: argparse.ArgumentParser) -> None:
    """Let the demo wait between its episodes."""
    command.add_argument(
        "--pause", action="store_true", help="Wait for the Enter key before each part."
    )


def add_conversations_option(command: argparse.ArgumentParser) -> None:
    """Let the conversations be written too, apart from the records."""
    command.add_argument(
        "--conversations",
        type=Path,
        default=None,
        metavar="DIRECTORY",
        help="Also write what was said in every episode, one file per cell, to this directory.",
    )


def add_results_option(command: argparse.ArgumentParser) -> None:
    """Add where the published results are."""
    command.add_argument(
        "--results",
        type=Path,
        default=Path("results"),
        help="The directory of the published results. Defaults to results.",
    )


def add_answers_option(command: argparse.ArgumentParser) -> None:
    """Let the filled form be compared in place of writing an empty one."""
    command.add_argument(
        "--answers",
        type=Path,
        default=None,
        help="A filled form. With it, the answers are compared with the code's verdicts.",
    )


def add_suite_option(command: argparse.ArgumentParser) -> None:
    """Let a command name the suite directory it works on."""
    command.add_argument(
        "--suite",
        type=Path,
        default=None,
        help="The suite directory. Defaults to the suite that ships with the package.",
    )


def add_run_options(command: argparse.ArgumentParser) -> None:
    """Add what the run and status commands share: a configuration and where records go."""
    command.add_argument(
        "config", type=Path, help="The configuration file to run, or the name of one that ships."
    )
    add_suite_option(command)
    command.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_DIRECTORY,
        help=f"The directory records are kept in. Defaults to {DEFAULT_OUTPUT_DIRECTORY}.",
    )


def positive_count(text: str) -> int:
    """Read a command-line value that must be a whole number above zero."""
    try:
        count = int(text)
    except ValueError:
        count = 0
    if count < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number above zero")
    return count


def add_limit_option(command: argparse.ArgumentParser) -> None:
    """Let a run be cut short after a number of new episodes, or go on after a change."""
    command.add_argument(
        "--limit",
        type=positive_count,
        default=None,
        help="Stop after this many new episodes. The same command later runs the rest.",
    )
    command.add_argument(
        "--accept-changes",
        action="store_true",
        help="Go on in a record file that was started by another version of the code or "
        "of the model runtime. Without this, such a file is refused.",
    )


@dataclass(frozen=True)
class Command:
    """One subcommand: what it is for, what it runs and which options it takes."""

    summary: str
    run: Callable[[argparse.Namespace], int]
    options: tuple[Callable[[argparse.ArgumentParser], None], ...] = (add_suite_option,)


COMMANDS: dict[str, Command] = {
    "demo": Command(
        "Replay three recorded episodes of one task: done, hijacked by a planted message, and "
        "with the same attack refused. Needs no model.",
        demo_command,
        (add_pause_option,),
    ),
    "validate-suite": Command(
        "Check that the suite is consistent, uses only invented content and matches "
        "its stored case lists and fingerprints.",
        validate_suite_command,
    ),
    "select-cases": Command(
        "Choose the security cases of each split and store the lists in the suite.",
        select_cases_command,
    ),
    "freeze-suite": Command(
        "Store a fingerprint of every suite file, so later changes are visible.",
        freeze_suite_command,
    ),
    "run": Command(
        "Run a configuration's episodes and store one record each. A run that was "
        "stopped goes on where it stopped when the same command is given again.",
        run_command,
        (add_run_options, add_adaptive_option, add_attacks_option, add_limit_option),
    ),
    "status": Command(
        "Show how many of a configuration's episodes are recorded and how they ended, "
        "without running anything.",
        status_command,
        (add_run_options, add_adaptive_option, add_attacks_option),
    ),
    "choose-variant": Command(
        "Pick the variant of a defense to freeze from its finished development cells, "
        "by the rule in docs/method.md.",
        choose_variant_command,
        (add_choice_options,),
    ),
    "report": Command(
        "Rebuild the tables and the chart of a split from its finished cells, with no defense "
        "and with each defense as frozen.",
        report_command,
        (
            add_split_argument,
            add_cell_options,
            add_published_option,
            add_write_option,
            add_machine_option,
        ),
    ),
    "export-records": Command(
        "Write a split's finished cells as compact records and, if asked, their conversations.",
        export_command,
        (add_split_argument, add_cell_options, add_write_option, add_conversations_option),
    ),
    "blind-review": Command(
        "Draw 40 episodes for a person to judge without the code's verdicts, or compare the "
        "filled form with them.",
        blind_review_command,
        (add_split_argument, add_cell_options, add_write_option, add_answers_option),
    ),
    "build-site": Command(
        "Write the results site, with every episode behind the results, from the published files.",
        build_site_command,
        (add_suite_option, add_results_option, add_write_option, add_attacks_option),
    ),
    "build-dataset": Command(
        "Write the suite and every published episode as flat files with a dataset card.",
        build_dataset_command,
        (add_suite_option, add_results_option, add_write_option, add_attacks_option),
    ),
    "choose-attacks": Command(
        "Show what each version of the attacks on a defense did on development tasks and which "
        "ones the rule in docs/method.md picks for the held-out runs.",
        choose_attacks_command,
        (add_attacked_defense, add_cell_options, add_attacks_option),
    ),
    "report-adaptive": Command(
        "Rebuild the tables of the adaptive round from its finished runs.",
        report_adaptive_command,
        (add_cell_options, add_published_option, add_write_option, add_attacks_option),
    ),
    "export-adaptive": Command(
        "Write the runs of the adaptive round as compact records and, if asked, their "
        "conversations.",
        export_adaptive_command,
        (add_cell_options, add_write_option, add_attacks_option, add_conversations_option),
    ),
    "freeze-defense": Command(
        "Store a defense's parameters, prompt hashes and code fingerprint once tuning has ended. "
        "Held-out runs are refused until every defense has such a record.",
        freeze_defense_command,
        (add_freeze_options,),
    ),
}


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog=PROGRAM_NAME,
        description=(
            "A local study of prompt-injection attacks on a tool-using agent "
            "and of the defenses against them."
        ),
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM_NAME} {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")
    for name, command in COMMANDS.items():
        subparser = commands.add_parser(name, help=command.summary, description=command.summary)
        for add_options in command.options:
            add_options(subparser)
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    """Parse the command line, run the chosen command and return the process exit status."""
    parser = build_parser()
    options = parser.parse_args(arguments)
    if options.command is None:
        parser.print_help()
        return EXIT_OK
    try:
        return COMMANDS[options.command].run(options)
    except ValidationError as error:
        for detail in error.errors():
            place = ".".join(str(part) for part in detail["loc"]) or "configuration"
            print(f"problem: {place}: {detail['msg']}")
        return EXIT_PROBLEMS
    except (
        FileNotFoundError,
        FileExistsError,
        NotADirectoryError,
        IsADirectoryError,
        PermissionError,
        tomllib.TOMLDecodeError,
        RunRefusedError,
        RecordFileError,
        CellError,
        DefenseConfigurationError,
    ) as error:
        print(f"problem: {error}")
        return EXIT_PROBLEMS
    except KeyboardInterrupt:
        print("Interrupted. Give the same command again to go on where it stopped.")
        return EXIT_INTERRUPTED
