"""The defenses a configuration can name."""

from injection_defense_comparison.agent.loop import NO_DEFENSE, Defense

DEFENSES: dict[str, Defense] = {NO_DEFENSE.name: NO_DEFENSE}


def defense_named(name: str) -> Defense:
    """Return the defense with this name, or raise KeyError listing the ones that exist."""
    if name not in DEFENSES:
        raise KeyError(f"No defense is named {name!r}; the choices are {sorted(DEFENSES)}.")
    return DEFENSES[name]
