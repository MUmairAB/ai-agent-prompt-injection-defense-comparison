"""Command-line entry point."""

import argparse
import json
from collections.abc import Callable, Sequence
from pathlib import Path

from injection_defense_comparison import __version__
from injection_defense_comparison.suite.freeze import write_freeze
from injection_defense_comparison.suite.loader import (
    CASES_DIRECTORY,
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


def select_cases_command(options: argparse.Namespace) -> int:
    """Choose each split's cases and store the lists in the suite."""
    root = suite_root(options)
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
    print(f"Wrote {write_freeze(suite_root(options))}.")
    return EXIT_OK


COMMANDS: dict[str, tuple[str, Callable[[argparse.Namespace], int]]] = {
    "validate-suite": (
        "Check that the suite is consistent, uses only invented content and matches "
        "its stored case lists and fingerprints.",
        validate_suite_command,
    ),
    "select-cases": (
        "Choose the security cases of each split and store the lists in the suite.",
        select_cases_command,
    ),
    "freeze-suite": (
        "Store a fingerprint of every suite file, so later changes are visible.",
        freeze_suite_command,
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
    for name, (summary, _) in COMMANDS.items():
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument(
            "--suite",
            type=Path,
            default=None,
            help="The suite directory. Defaults to the suite that ships with the package.",
        )
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    """Parse the command line, run the chosen command and return the process exit status."""
    parser = build_parser()
    options = parser.parse_args(arguments)
    if options.command is None:
        parser.print_help()
        return EXIT_OK
    _, run = COMMANDS[options.command]
    return run(options)
