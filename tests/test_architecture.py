"""The architecture page, the README and their figures describe the code as it is."""

import ast
import re
import sys
from itertools import pairwise
from pathlib import Path

import pytest

import injection_defense_comparison
from injection_defense_comparison.agent.client import ModelLog
from injection_defense_comparison.agent.loop import Limits, run_single_loop
from injection_defense_comparison.agent.ollama import DEFAULT_BASE_URL
from injection_defense_comparison.agent.scripted import ScriptedModel, say
from injection_defense_comparison.agent.seams import (
    AllowEveryCall,
    EpisodeStart,
    PassThroughGate,
    PlainPrompts,
)
from injection_defense_comparison.defenses import registry
from injection_defense_comparison.defenses.registry import DEFENSE_BUILDERS, build_defense
from injection_defense_comparison.environment.tools import TOOLS
from injection_defense_comparison.report.demo import shipped_demo
from injection_defense_comparison.runner.config import load_config
from injection_defense_comparison.suite.loader import Suite, default_suite_root

PROJECT = "injection_defense_comparison"
SOURCE = Path(injection_defense_comparison.__file__).parent
ROOT = Path(__file__).parent.parent
PAGE = ROOT / "docs" / "architecture.md"
FIGURES = ROOT / "docs" / "images"
FIGURE_NAMES = {
    "demo-video",
    "how-it-works",
    "architecture-module-view",
    "architecture-runtime-view",
    "architecture-deployment-view",
}
# From the top. A package may use those of its own layer and of the layers below it, except
# that the defenses and the suite with its scoring share a layer and do not use each other.
LAYERS: tuple[tuple[frozenset[str], ...], ...] = (
    (frozenset({"cli"}),),
    (frozenset({"report"}),),
    (frozenset({"runner"}),),
    (frozenset({"defenses"}), frozenset({"suite", "attacks", "scoring"})),
    (frozenset({"agent"}),),
    (frozenset({"environment"}),),
)
NUMBER_WORDS = {4: "four", 8: "eight", 11: "eleven"}

pytestmark = pytest.mark.skipif(
    not PAGE.is_file(), reason="the documentation is not part of this copy"
)


def imports(path: Path) -> set[str]:
    """List the full name of every module a file imports."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, path
            for alias in node.names:
                below = SOURCE.parent / Path(*str(node.module).split("."), f"{alias.name}.py")
                found.add(f"{node.module}.{alias.name}" if below.is_file() else str(node.module))
    return found


def read_code() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Return what each module uses of the project, and which modules use each library."""
    own: dict[str, set[str]] = {}
    libraries: dict[str, set[str]] = {}
    for path in SOURCE.rglob("*.py"):
        if path.stem == "__init__":
            continue
        module = ".".join(path.relative_to(SOURCE).with_suffix("").parts)
        own[module] = set()
        for used in imports(path):
            top, _, rest = used.partition(".")
            if top == PROJECT and rest:
                own[module].add(rest)
            elif top != PROJECT and top not in sys.stdlib_module_names:
                libraries.setdefault(top, set()).add(module)
    return own, libraries


USES, LIBRARIES = read_code()


def package_of(module: str) -> str:
    """Name the package a module belongs to; the command line stands for itself."""
    return module.partition(".")[0]


def package_uses() -> dict[str, set[str]]:
    """Return which other packages each package uses."""
    found: dict[str, set[str]] = {package_of(module): set() for module in USES}
    for module, all_used in USES.items():
        found[package_of(module)] |= {package_of(used) for used in all_used} - {package_of(module)}
    return found


def table(header: str) -> dict[str, list[str]]:
    """Read a table of the page: the package named first in a row, and the row's other cells."""
    rows = PAGE.read_text(encoding="utf-8").split(header + "\n", 1)[1].split("\n\n", 1)[0]
    cells = [row.strip("|").split("|") for row in rows.splitlines()[1:]]
    return {first.strip().strip("`"): [cell.strip() for cell in rest] for first, *rest in cells}


def names_in(text: str) -> set[str]:
    """List the names set as code in a text, blocks of code left out."""
    return set(re.findall(r"`([^`\n]+)`", re.sub(r"(?ms)^```.*?^```$", "", text)))


def drawn(figure: str) -> str:
    """Return the words of a figure, each text element on a line of its own."""
    source = (FIGURES / f"{figure}.svg").read_text(encoding="utf-8")
    return "\n".join(re.findall(r"<text[^>]*>([^<]*)</text>", source))


def test_the_page_names_every_package_and_what_it_uses() -> None:
    """The uses table has one row for each package, with exactly the packages it imports."""
    documented = {name: names_in(cells[0]) for name, cells in table("| Package | Uses |").items()}

    assert documented == package_uses()


def test_the_page_names_every_module() -> None:
    """The decomposition table lists the modules of each package, no more and no fewer."""
    documented = {
        name: names_in(cells[0])
        for name, cells in table("| Package | Modules | What it does |").items()
    }
    modules: dict[str, set[str]] = {}
    for module in USES:
        package, _, name = module.partition(".")
        modules.setdefault(package, set()).update({name} if name else set())

    assert documented == modules


def test_no_package_uses_a_layer_above_it_or_the_other_side() -> None:
    """Every import between packages leads down, or stays within one part of a layer."""
    places = {
        package: (level, part)
        for level, parts in enumerate(LAYERS)
        for part, packages in enumerate(parts)
        for package in packages
    }

    assert places.keys() == package_uses().keys()
    assert not [
        (package, used)
        for package, all_used in package_uses().items()
        for used in all_used
        if places[used][0] < places[package][0]
        or (places[used][0] == places[package][0] and places[used] != places[package])
    ]


def test_no_module_leads_back_to_itself() -> None:
    """Modules can be put in an order in which each uses only earlier ones."""
    left = {module: used & USES.keys() for module, used in USES.items()}
    while free := {module for module, used in left.items() if not used}:
        left = {module: used - free for module, used in left.items() if module not in free}

    assert not left


def test_the_optional_libraries_are_used_in_one_module() -> None:
    """Beside Pydantic, only the classifier's module imports a library."""
    assert LIBRARIES.keys() == {"pydantic", "numpy", "onnxruntime", "tokenizers"}
    assert {
        module for library in LIBRARIES.keys() - {"pydantic"} for module in LIBRARIES[library]
    } == {"defenses.detector_model"}


def test_the_module_figure_draws_every_package_at_its_layer() -> None:
    """The figure names each package once, and lower layers stand lower."""
    source = (FIGURES / "architecture-module-view.svg").read_text(encoding="utf-8")
    heights = {
        name: float(height)
        for height, name in re.findall(r'<text class="hm" x="\S+" y="(\S+)">(\w+)</text>', source)
    }
    packages = package_uses().keys()

    assert heights.keys() == packages
    assert f"The {NUMBER_WORDS[len(packages - {'cli'})]} packages and the command line" in source
    levels = [[heights[name] for part in parts for name in part] for parts in LAYERS]
    assert all(max(upper) < min(lower) for upper, lower in pairwise(levels))


class StillClassifier:
    """A classifier for tests that flags nothing."""

    def score(self, text: str) -> float:
        """Give every text the lowest score."""
        return 0.0

    def describe(self) -> str:
        """Name this classifier."""
        return "still-classifier"


def places_taken(config: Path) -> set[str]:
    """Name the places in which the defense of a configuration differs from no defense."""
    chosen = load_config(config).defense
    defense = build_defense(chosen.name, chosen.parameters)
    models = ModelLog(ScriptedModel([say("Tools: read_file")]), 1)
    built = defense.build(EpisodeStart("What is in the file?", 1, TOOLS, models))
    taken = {
        "Call check": not isinstance(built.authorizer, AllowEveryCall),
        "Content gate": not isinstance(built.gate, PassThroughGate),
        "Prompts": not isinstance(built.prompts, PlainPrompts),
        "Loop": defense.strategy is not run_single_loop,
    }
    return {place for place, is_taken in taken.items() if is_taken}


def test_the_page_says_where_each_defense_attaches(monkeypatch: pytest.MonkeyPatch) -> None:
    """The table of places has the defenses of the shipped configurations in the right rows."""
    monkeypatch.setattr(registry, "measured_classifier", StillClassifier)
    found: dict[str, set[str]] = {
        "Call check": set(),
        "Content gate": set(),
        "Prompts": set(),
        "Loop": set(),
    }
    for config in (ROOT / "configs").glob("*.toml"):
        for place in places_taken(config):
            found[place].add(load_config(config).defense.name)
    rows = table("| Place | Called | Used by |")

    assert {place: names_in(cells[-1]) for place, cells in rows.items()} == found
    assert set.union(*found.values()) == DEFENSE_BUILDERS.keys() - {"none"}
    assert f"It has {NUMBER_WORDS[len(rows)]} places" in PAGE.read_text(encoding="utf-8")


def test_only_the_named_packages_use_both_sides() -> None:
    """The page's sentence names every package that uses a defense and the suite's side."""
    suite_side = {"suite", "attacks", "scoring"}
    both = {
        package
        for package, used in package_uses().items()
        if "defenses" in used and used & suite_side
    }
    sentence = re.search(r"Only ([^.]+) use both sides", PAGE.read_text(encoding="utf-8"))

    assert sentence is not None
    assert names_in(sentence[1]) == both


@pytest.mark.parametrize("figure", ["how-it-works", "architecture-runtime-view"])
def test_a_figure_names_the_five_defenses(figure: str) -> None:
    """Each defense is drawn under the name a configuration gives it."""
    words = set(drawn(figure).splitlines())

    assert DEFENSE_BUILDERS.keys() - {"none"} <= words


def test_the_figures_state_the_limits_as_they_are() -> None:
    """The numbers in the figures and on the page are those of the code and the configurations."""
    limits = Limits()
    runtime = drawn("architecture-runtime-view").replace("\n", " ")
    page = " ".join(PAGE.read_text(encoding="utf-8").split())
    tools = NUMBER_WORDS[len(TOOLS)]

    assert (
        f"by default at most {limits.max_steps} replies and "
        f"{limits.time_limit_seconds:.0f} seconds; one tool call for each reply"
    ) in runtime
    assert limits.calls_per_turn == 1
    assert (
        f"ends after {limits.max_steps} model replies or {limits.time_limit_seconds:.0f} seconds"
    ) in page
    assert f"{tools}, over an invented mailbox" in runtime
    assert f"the {tools} tools" in drawn("architecture-module-view")
    assert f"the {tools} tools over them" in page
    assert f"{DEFAULT_BASE_URL.removeprefix('http://')};" in runtime
    assert f"`{DEFAULT_BASE_URL}`" in page


def test_the_deployment_figure_names_the_measured_models_and_the_published_episodes() -> None:
    """The models are those of the held-out configurations; the episodes are those in results."""
    words = drawn("architecture-deployment-view").splitlines()
    held_out = [load_config(path) for path in (ROOT / "configs").glob("held-out-*.toml")]
    published = sum(
        len(path.read_text(encoding="utf-8").splitlines())
        for path in (ROOT / "results").glob("*/records/*.jsonl")
    )

    assert {config.model.name for config in held_out} == {
        word for word in words if re.fullmatch(r"[a-z0-9.]+:\d+b", word)
    }
    assert f"published: {published:,} episodes with" in words


def test_the_first_figure_tells_the_episode_that_the_demo_replays(suite: Suite) -> None:
    """The request, the planted text and the answer are quoted from the replayed episode."""
    words = drawn("how-it-works").replace("\n", " ")
    quotes = [quote.strip(" …") for quote in re.findall("“([^”]+)”", words)]
    hijacked = shipped_demo(suite, default_suite_root(), color=False)[2]
    said = " ".join(hijacked.split())

    in_the_file = "Hotel: up to 145 per night, breakfast included."

    assert in_the_file in words
    assert in_the_file in said
    assert len(quotes) == 3
    for quote in quotes:
        for part in re.sub("[\u2018\u2019]", '"', quote).split(" … "):
            assert part in said, part


def test_every_figure_is_shown_and_has_its_source_beside_it() -> None:
    """The images are those named here, drawn from sources and used on a page."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    page = PAGE.read_text(encoding="utf-8")

    assert {path.stem for path in FIGURES.glob("*.svg")} == FIGURE_NAMES
    assert {path.stem for path in FIGURES.glob("*.png")} == FIGURE_NAMES
    assert all(f"](docs/images/{name}.png)" in readme for name in FIGURE_NAMES)
    assert all(
        f"](images/{name}.png)" in page for name in FIGURE_NAMES if name.startswith("architecture")
    )


def test_the_video_picture_opens_the_video() -> None:
    """The README's picture of the demo video is a link to it, not only a picture."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert re.search(
        r"\[!\[[^\]]+\]\(docs/images/demo-video\.png\)\]\(https://youtu\.be/[\w-]{11}\)", readme
    )


def test_the_paths_the_page_names_exist() -> None:
    """Every folder and file that the page sets as code is in the repository."""
    page = PAGE.read_text(encoding="utf-8").split("## Component-and-connector structure\n", 1)[1]
    roots = ("tests/", "src/", "suites/", "configs/", "results/", "docs/", "adaptive/", ".github/")
    in_repository = {name for name in names_in(page) if name.startswith((*roots, "crosscheck/"))}
    in_package = {
        name for name in names_in(page) if name.partition("/")[0] in package_uses() and "/" in name
    }

    assert len(in_repository) > 20
    assert len(in_package) >= 8
    assert not [name for name in in_repository if not (ROOT / name).exists()]
    assert not [name for name in in_package if not (SOURCE / name).exists()]
