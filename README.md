# AI agent prompt-injection defense comparison

A tool-using agent reads mail, web pages and documents that an attacker can partly write. This project measures, on small local models, how often text planted in that content makes the agent act for the attacker, how much each of several defenses reduces that, and what each defense costs in usefulness, time and model calls.

Everything runs on one machine. The mailbox, calendar, files and web pages are simulated, every person and address is invented, and no tool has any effect outside the process.

## Status

Under construction. No results have been measured yet, so this page makes no claims about any model or defense. The question, the method and the findings will be written here when the measurements exist.

## Development

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

The tests need no model and no network; the test harness blocks every socket connection.

## License

MIT. See [LICENSE](LICENSE).
