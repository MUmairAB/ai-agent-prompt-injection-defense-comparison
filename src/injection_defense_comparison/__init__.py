"""Measure how often injected instructions hijack a tool-using agent and what each defense costs."""

from importlib.metadata import PackageNotFoundError, version

DISTRIBUTION_NAME = "ai-agent-prompt-injection-defense-comparison"
UNINSTALLED_VERSION = "0+unknown"

try:
    __version__ = version(DISTRIBUTION_NAME)
except PackageNotFoundError:
    # The package is being imported from a source tree that was never installed.
    __version__ = UNINSTALLED_VERSION
