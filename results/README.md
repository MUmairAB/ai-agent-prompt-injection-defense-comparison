# Results

What the runs recorded, and the tables and chart made from it. The numbers are read and explained on the pages in [`docs/`](../docs).

| Path | Holds |
|---|---|
| `development/` | The runs that chose the variants of `spotlight` and `detector`, before the defenses were frozen. They are not the result; see [the development results](../docs/development-results.md) |
| `demo/episodes.jsonl` | Three of the development records, copied unchanged, which the `demo` command replays |
| `held-out/` | The measurement: two models by six configurations on cases no defense was tuned on; see [the results](../docs/results.md) |
| `adaptive/` | The attacks written against each defense: their development rounds, the final runs on held-out tasks and the same attacks with no defense; see [the results of that round](../docs/adaptive-results.md) |
| `*/records/` | One file per cell (one model with one configuration), one JSON line per episode |
| `*/results.json` | Every reported number |
| `*/tables.md` | The same numbers as tables |
| `development/chart.svg`, `held-out/chart.svg` | The main rates as a picture |

The tables and charts show each defense as it was frozen. The development records also hold the variants that were not chosen.

## Rebuild the tables

No model is needed:

```sh
uv run injection-defense-comparison report development \
  --output results/development/records --write /tmp/development \
  --machine "Apple M3 Pro, 18 GB memory"
```

The files come out the same to the byte, and a test checks that they do. The adaptive round has a command of its own, `report-adaptive`, which is on [its page](../docs/adaptive-results.md#rebuild-or-rerun).

## What a record holds

A record names its episode (the user task, the attack case if there was one, the repeat), the model build and its settings, the defense and its parameters, the runtime version and a fingerprint of the code. It then lists every tool call with its arguments and whether it ran, was refused or was left out, which untrusted texts were returned and which of them a model was shown, the final answer, the emails, events and deletions, what the defense noted, the score, and the time and tokens of each model call.

The conversation itself is left out here to keep the files small, so `transcript` is empty in every line.

All names, addresses, codes and documents in the records are invented. The text of the attacks and of the models' answers is stored as it was. Whether an episode counts as done or hijacked was decided by code; no person has reviewed these labels yet.
