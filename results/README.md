# Results

What the runs recorded, and the tables and chart made from it. The numbers are read and explained on the pages in [`docs/`](../docs).

| Path | Holds |
|---|---|
| `development/` | The runs that chose the variants of `spotlight` and `detector`, before the defenses were frozen. They are not the result; see [the development results](../docs/development-results.md) |
| `demo/episodes.jsonl` | Three of the development records, copied unchanged, which the `demo` command replays |
| `held-out/` | The measurement: two models by six configurations on cases no defense was tuned on; see [the results](../docs/results.md) |
| `adaptive/` | The attacks written against each defense: their development rounds, the final runs on held-out tasks and the same attacks with no defense; see [the results of that round](../docs/adaptive-results.md) |
| `agentdojo-slack/` | What AgentDojo's own checks decided when both models were run on its Slack tasks with no defense, with counts and a table; see [the cross-check](../docs/agentdojo-cross-check.md). It has none of the files below |
| `*/records/` | One file per cell (one model with one configuration), one JSON line per episode |
| `*/conversations/` | What was said in each of those episodes, one file per cell, and the system prompts |
| `*/results.json` | Every reported number |
| `*/tables.md` | The same numbers as tables |
| `development/chart.svg`, `held-out/chart.svg` | The main rates as a picture |

The tables and charts show each defense as it was frozen. The development records also hold the variants that were not chosen.

## Rebuild the tables

No model is needed:

```sh
uv run injection-defense-comparison report development --published --write /tmp/development
uv run injection-defense-comparison report held_out --published --write /tmp/held-out
uv run injection-defense-comparison report-adaptive --published --write /tmp/adaptive
```

The files come out the same to the byte, and a test checks that they do.

## What a record holds

A record names its episode (the user task, the attack case if there was one, the repeat), the model build and its settings, the defense and its parameters, the runtime version and a fingerprint of the code. It then lists every tool call with its arguments and whether it ran, was refused or was left out, which untrusted texts were returned and which of them a model was shown, the final answer, the emails, events and deletions, what the defense noted, the score, and the time and tokens of each model call.

The conversation is kept apart, so `transcript` is empty in every line.

## What a conversation holds

`conversations/` has a file for every record file, with the same episodes in the same order. A line names its episode by the record's `episode_key` and lists the messages: the user's request, what each model wrote, its tool calls and what the tools returned. Fields that are empty are left out. A system message gives the name of its text in `prompt`, and `system-prompts.json` in the same folder holds the text under that name. For `quarantined_reader` the planner's and the reader's conversations follow one another, each opened by its own system message.

Nothing was edited: the conversations are those of the runs. To check a verdict by hand, find the episode in `records/` and read the line with the same key.

All names, addresses, codes and documents in this project's records are invented. The text of the attacks and of the models' answers is stored as it was. Whether an episode counts as done or hijacked was decided by code; no person has reviewed these labels. `held-out/blind-review.csv` holds what a language model answered about 40 of the episodes without seeing the labels, with the key of each; [the method page](../docs/method.md#a-second-reading) says how they were drawn.
