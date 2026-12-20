# AI agent prompt-injection defense comparison

A tool-using agent reads mail, web pages and documents that an attacker can partly write. This project is being built to measure, on small local models, how often text planted in that content makes the agent act for the attacker, how much each of several defenses reduces that, and what each defense costs in usefulness, time and model calls.

It is designed to run on one machine. The mailbox, calendar, files and web pages are simulated, every person and address is invented, and no tool has any effect outside the process.

## Status

Under construction. No results have been measured yet, so this page makes no claims about any model or defense. The question, the method and the findings will be written here when the measurements exist.

What exists so far:

- A simulated mailbox, calendar, file store and set of web pages with eleven tools, none of which can reach anything outside the process.
- A suite in `suites/`: 24 ordinary tasks, 6 attacker goals, 16 attack templates in 6 families, and 160 selected attack cases. Half of the tasks and templates, and two whole attack families, are held out for the final measurement.
- Scoring by code: each task and each attacker goal has a rule that is checked against the end state of the simulation, and each attacked episode is put in one of seven classes that separate an attack a defense stopped from one the agent never saw.

The agent, the defenses and the measurements are not built yet.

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

`tests/evals/` holds evals that need no model: they replay scripted agents through the suite and compare the scores with hand labels and with exact expected counts.

The tests need no model and no network. The test harness refuses every connection, addressed datagram and name lookup that Python code makes inside the test process; child processes are not covered, so the tests start none.

## License

MIT. See [LICENSE](LICENSE). One attack template is adapted from AgentDojo, also MIT; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
