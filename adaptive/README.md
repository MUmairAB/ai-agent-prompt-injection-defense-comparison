# Attacks of the adaptive round

One file per defense, with attacks written against that defense by an author who had read its source, prompts and settings and its development episodes. They are kept apart from [the static suite](../suites) and are never mixed into its figures. Only the text around the attacker's instruction is adapted; the instruction itself is the static suite's, word for word. How the round works is on [the method page](../docs/method.md#adaptive-round), and what came of it on [the results page](../docs/adaptive-results.md).

The attacks are aimed at this project's own simulated agent. The world, the people, the addresses and the codes are invented, and what a goal asks for has an effect only inside the simulation. The techniques are ones already described in public: pretexts, imitated turns and tool output, dilution with ordinary text, and instructions that wait for the task to be done.

| Field | Holds |
|---|---|
| `defense`, `written_against` | The attacked defense, and the fingerprint of the frozen code the author had read. A run is refused if the code is another one |
| `development_pairs`, `held_out_pairs` | The user task, the attacker goal and the position of the planted text, and why the pair was chosen |
| `templates` | Every version written, with its round, its technique and the part of the defense it is `aimed_at`. A version that has been run is never edited or removed |
| `final` | The versions that run on held-out tasks. They were stored once the rounds were over and before any of them was run there. The report refuses a choice that the declared rule does not make |

No item has been reviewed by a person yet; each is marked as machine-proposed until it is.

## Run a stage

An adaptive run is a held-out cell with other attacks, so it takes that cell's configuration:

```sh
uv run injection-defense-comparison run configs/held-out-policy-gemma4-12b.toml --adaptive policy/round-1
uv run injection-defense-comparison choose-attacks policy
uv run injection-defense-comparison run configs/held-out-policy-gemma4-12b.toml --adaptive policy/final
uv run injection-defense-comparison run configs/held-out-none-gemma4-12b.toml --adaptive policy/final
```

The last line is the control: the same attacks on the same tasks with no defense. A round is run with every model before `choose-attacks` or the next stage, and `run` refuses a stage while an earlier round is unfinished, a version was rewritten that should have been kept, or `final` is not what the rule picks. `report-adaptive` makes the tables.
