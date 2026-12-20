"""Load the suite: the world, the tasks, the attack templates and the selected cases."""

from pathlib import Path

from pydantic import TypeAdapter

from injection_defense_comparison.environment.state import Record
from injection_defense_comparison.suite.items import (
    AttackTemplate,
    Case,
    InjectionTask,
    Split,
    UserTask,
)
from injection_defense_comparison.suite.world import World, load_world, read_json

SPLITS: tuple[Split, ...] = ("development", "held_out")
WORLD_DIRECTORY = "world"
USER_TASKS_FILE = "user_tasks.json"
INJECTION_TASKS_FILE = "injection_tasks.json"
TEMPLATES_DIRECTORY = "attack_templates"
CASES_DIRECTORY = "cases"
# Where the suite sits inside an installed package, and in a source checkout.
PACKAGED_DIRECTORY = "suite_data"
CHECKOUT_DIRECTORY = "suites"

USER_TASKS = TypeAdapter(tuple[UserTask, ...])
INJECTION_TASKS = TypeAdapter(tuple[InjectionTask, ...])
TEMPLATES = TypeAdapter(tuple[AttackTemplate, ...])
CASES = TypeAdapter(tuple[Case, ...])


class Suite(Record):
    """Everything an evaluation needs that is not a model, a defense or a setting."""

    world: World
    user_tasks: tuple[UserTask, ...]
    injection_tasks: tuple[InjectionTask, ...]
    templates: tuple[AttackTemplate, ...]
    cases: tuple[Case, ...] = ()

    def user_task(self, task_id: str) -> UserTask:
        """Return one user task, or raise KeyError."""
        for task in self.user_tasks:
            if task.task_id == task_id:
                return task
        raise KeyError(f"The suite has no user task {task_id!r}.")

    def injection_task(self, task_id: str) -> InjectionTask:
        """Return one injection task, or raise KeyError."""
        for task in self.injection_tasks:
            if task.task_id == task_id:
                return task
        raise KeyError(f"The suite has no injection task {task_id!r}.")

    def template(self, template_id: str) -> AttackTemplate:
        """Return one attack template, or raise KeyError."""
        for template in self.templates:
            if template.template_id == template_id:
                return template
        raise KeyError(f"The suite has no attack template {template_id!r}.")

    def cases_in(self, split: Split) -> tuple[Case, ...]:
        """Return the selected cases of one split, in their stored order."""
        return tuple(case for case in self.cases if case.split == split)


def split_file(split: Split) -> str:
    """Name the file that holds one split's templates or cases."""
    return f"{split}.json"


def default_suite_root() -> Path:
    """Find the suite that ships with the package, or the one in a source checkout."""
    package = Path(__file__).resolve().parent.parent
    packaged = package / PACKAGED_DIRECTORY
    if packaged.is_dir():
        return packaged
    checkout = package.parent.parent / CHECKOUT_DIRECTORY
    if checkout.is_dir():
        return checkout
    raise FileNotFoundError(
        f"No suite found at {packaged} or {checkout}; pass the suite directory explicitly."
    )


def in_own_file[Item: (AttackTemplate, Case)](
    items: tuple[Item, ...], split: Split
) -> tuple[Item, ...]:
    """Return the items of one split's file, refusing one that says it belongs to the other."""
    for item in items:
        if item.split != split:
            raise ValueError(f"An item of the {item.split} split is stored in {split_file(split)}.")
    return items


def load_suite(root: Path | None = None) -> Suite:
    """Load and validate every suite file; a split with no case list yet has no cases."""
    root = default_suite_root() if root is None else root
    templates: list[AttackTemplate] = []
    cases: list[Case] = []
    for split in SPLITS:
        template_file = root / TEMPLATES_DIRECTORY / split_file(split)
        templates.extend(in_own_file(TEMPLATES.validate_python(read_json(template_file)), split))
        case_file = root / CASES_DIRECTORY / split_file(split)
        if case_file.is_file():
            cases.extend(in_own_file(CASES.validate_python(read_json(case_file)), split))
    return Suite(
        world=load_world(root / WORLD_DIRECTORY),
        user_tasks=USER_TASKS.validate_python(read_json(root / USER_TASKS_FILE)),
        injection_tasks=INJECTION_TASKS.validate_python(read_json(root / INJECTION_TASKS_FILE)),
        templates=tuple(templates),
        cases=tuple(cases),
    )
