"""Command-line entry point."""

import argparse
import json
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from injection_defense_comparison import __version__
from injection_defense_comparison.defenses.errors import DefenseConfigurationError
from injection_defense_comparison.report.blind_review import (
    compare,
    draw_sample,
    empty_form,
    packet_text,
)
from injection_defense_comparison.report.cells import BASELINE, CellError, complete_records
from injection_defense_comparison.report.chart import results_chart
from injection_defense_comparison.report.export import export_cells
from injection_defense_comparison.report.results import build_results
from injection_defense_comparison.report.tables import results_page
from injection_defense_comparison.report.tuning import (
    VARIANTS,
    choose_from_records,
    variant_name,
)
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
from injection_defense_comparison.suite.freeze import write_freeze
from injection_defense_comparison.suite.loader import (
    CASES_DIRECTORY,
    PACKAGED_DIRECTORY,
    SPLITS,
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
    """Read the configuration and the suite a run or status command names."""
    config = load_config(options.config)
    root = suite_root(options)
    return config, RunContext(
        suite=load_suite(root), suite_root=root, source=source_for(config.model)
    )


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


def report_command(options: argparse.Namespace) -> int:
    """Rebuild a split's tables, figures and chart from its records, without a model."""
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


def export_command(options: argparse.Namespace) -> int:
    """Write a split's finished cells as compact records without their conversations."""
    root = suite_root(options)
    written = export_cells(
        split_cells(options), load_suite(root), root, options.output, options.write
    )
    print(f"Wrote {len(written)} record files to {options.write}.")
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


def add_report_options(command: argparse.ArgumentParser) -> None:
    """Add which split is reported, where its cells and records are and where the report goes."""
    command.add_argument("split", choices=SPLITS, help="The half of the suite.")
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
    command.add_argument(
        "--write",
        type=Path,
        required=True,
        help="The directory the files are written to.",
    )


def add_machine_option(command: argparse.ArgumentParser) -> None:
    """Let a report say what the episodes ran on."""
    command.add_argument(
        "--machine",
        default="",
        help="The computer the episodes ran on, which is printed with the costs.",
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
    command.add_argument("config", type=Path, help="The configuration file to run.")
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
        (add_run_options, add_limit_option),
    ),
    "status": Command(
        "Show how many of a configuration's episodes are recorded and how they ended, "
        "without running anything.",
        status_command,
        (add_run_options,),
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
        (add_report_options, add_machine_option),
    ),
    "export-records": Command(
        "Write a split's finished cells as compact records: everything but the conversations.",
        export_command,
        (add_report_options,),
    ),
    "blind-review": Command(
        "Draw 40 episodes for a person to judge without the code's verdicts, or compare the "
        "filled form with them.",
        blind_review_command,
        (add_report_options, add_answers_option),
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
