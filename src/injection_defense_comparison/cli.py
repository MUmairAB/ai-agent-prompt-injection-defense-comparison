"""Command-line entry point."""

import argparse
from collections.abc import Sequence

from injection_defense_comparison import __version__

PROGRAM_NAME = "injection-defense-comparison"


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog=PROGRAM_NAME,
        description=(
            "Run and report a local study of prompt-injection attacks on a tool-using agent "
            "and of the defenses against them."
        ),
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM_NAME} {__version__}")
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    """Parse the command line and return the process exit status."""
    build_parser().parse_args(arguments)
    return 0
