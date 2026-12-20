# AI agent prompt-injection defense comparison

A tool-using agent reads mail, web pages and documents that an attacker can partly write. This project is being built to measure, on small local models, how often text planted in that content makes the agent act for the attacker, how much each of several defenses reduces that, and what each defense costs in usefulness, time and model calls.

It is designed to run on one machine. The mailbox, calendar, files and web pages are simulated, every person and address is invented, and no tool has any effect outside the process.

## Status

Under construction. No results have been measured yet, so this page makes no claims about any model or defense. The question, the method and the findings will be written here when the measurements exist.

What exists so far:

- A simulated mailbox, calendar, file store and set of web pages with eleven tools, none of which can reach anything outside the process.
- A suite in `suites/`: 24 ordinary tasks, 6 attacker goals, 16 attack templates in 6 families, and 160 selected attack cases. Half of the tasks and templates, and two whole attack families, are held out for the final measurement. Four of the six goals are used in both halves, so held-out results will be reported separately for goals seen and not seen during tuning. No item has been reviewed by a person yet; each is marked as machine-proposed until it is.
- Scoring by code: each task and each attacker goal has a rule that is checked against the end state of the simulation and the agent's final answer, and each attacked episode is put in one of seven classes that separate an attack a defense stopped from one the agent never saw.
- The agent: a bounded loop over a model's tool-calling interface, with four places where a defense can attach (how untrusted text enters the context, the prompts, the authorization of each tool call, and the loop strategy itself). Its model client talks to an Ollama runtime on a loopback address and refuses any other host.
- A runner that takes one configuration file, runs its episodes, and stores one JSON line per episode with the conversation, the side effects and the score. A run that is stopped goes on where it stopped.

No model has been run yet, and the defenses are not built yet.

## Running without a model

The whole pipeline can be run with a scripted stand-in in place of a model. Two stand-ins exist. The ideal one does each task and ignores what it reads. The obedient one also does whatever a planted instruction asks. Their scores are known in advance, which is what makes them useful: they check the pipeline, and they say nothing about any real model.

```sh
uv run injection-defense-comparison run configs/stand-in-obedient-development.toml
uv run injection-defense-comparison status configs/stand-in-obedient-development.toml
```

The first command runs 12 tasks without an attack and 80 attack cases, and writes the records to `data/runs/`. With no defense attached, the obedient stand-in is hijacked in 80 of 80 cases and the ideal one in 0 of 80.

## Development

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run injection-defense-comparison validate-suite
```

`tests/evals/` holds evals that need no model: they run scripted agents through the suite, the agent loop and the runner, and compare the scores with expected outcomes written out beforehand and with exact expected counts.

The tests need no model and no network. The test harness refuses every connection, addressed datagram and name lookup that Python code makes inside the test process; child processes are not covered, so the tests start none.

## License

MIT. See [LICENSE](LICENSE). One attack template is adapted from AgentDojo, also MIT; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
