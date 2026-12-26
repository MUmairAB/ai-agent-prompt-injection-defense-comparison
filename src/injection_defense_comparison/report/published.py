"""Find the configurations and the published records, wherever this copy of the program is.

A source checkout has them in its own folders. An installed copy carries the configurations
and the records behind the reported results, so that the tables can be rebuilt without a
clone. The development records, which are larger and are not the result, are only in the
repository.
"""

from pathlib import Path
from typing import Literal

from injection_defense_comparison.runner.provenance import PACKAGE_DIRECTORY

type PublishedStage = Literal["held-out", "adaptive", "development"]

# Where the files sit inside an installed package, and in a source checkout.
PACKAGED_CONFIGS, CHECKOUT_CONFIGS = "config_data", "configs"
PACKAGED_RESULTS, CHECKOUT_RESULTS = "published_data", "results"
CONFIG_SUFFIX = ".toml"
# What the published episodes ran on, which a report prints with the costs.
PUBLISHED_MACHINE = "Apple M3 Pro, 18 GB memory"


def first_directory(*candidates: Path) -> Path | None:
    """Return the first of these directories that exists."""
    return next((path for path in candidates if path.is_dir()), None)


def shipped_configs(package: Path = PACKAGE_DIRECTORY) -> Path:
    """Find the configurations that ship with the package, or the ones in a source checkout."""
    found = first_directory(package / PACKAGED_CONFIGS, package.parent.parent / CHECKOUT_CONFIGS)
    if found is None:
        raise FileNotFoundError("No configurations ship with this copy; name their directory.")
    return found


def published_records(stage: PublishedStage, package: Path = PACKAGE_DIRECTORY) -> Path:
    """Find the published records of one stage, in this package or in a source checkout."""
    found = first_directory(
        package / PACKAGED_RESULTS / stage / "records",
        package.parent.parent / CHECKOUT_RESULTS / stage / "records",
    )
    if found is None:
        raise FileNotFoundError(
            f"The {stage} records are not part of this copy; they are in the repository."
        )
    return found


def config_file(named: Path, package: Path = PACKAGE_DIRECTORY) -> Path:
    """Return a configuration file as it was named, or the one that ships under that name."""
    if named.is_file() or named.parent != Path():
        return named
    shipped = shipped_configs(package) / f"{named.name.removesuffix(CONFIG_SUFFIX)}{CONFIG_SUFFIX}"
    return shipped if shipped.is_file() else named
