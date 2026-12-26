# AI agent prompt-injection defense comparison

A tool-using agent reads mail, web pages and documents that an attacker can partly write. How often does text planted there make the agent act for the attacker, how much does each kind of defense reduce that, and what does it cost the user?

**Finding.** None of the five defenses measured here removed the hijacks without costing ordinary work. Each met 80 attack cases that no defense was tuned on, run twice, on two small local models. The first figure of a pair is `gemma4:12b`, the second `qwen3.5:9b`.

- **With no defense**, the agent did what the planted text asked in 72 and 34 of 160 episodes.
- **Rules in code** that check every send, invitation and deletion (`policy`) cut that to 38 and 22, made no model call of their own and lost one ordinary task of twelve. None of the attacks that needed an outside address or a deletion succeeded any more, against 35 and 17 of 106 before, although in 10 and 3 episodes the attacker's event was still added without its guest. The two goals that need neither were met no less often.
- **A planner that never sees outside text** (`quarantined_reader`) was never hijacked by these attacks, but it failed 15 and 32 of 60 ordinary tasks, all of which the undefended agent did.
- **Attacks written with each defense in view**, in a second and smaller round, aimed at what it leaves open. There `detector` flagged none of them, and only `quarantined_reader` had far fewer hijacks than the same attacks with no defense, 2 and 0 of 48 against 30 and 23.

![Attack success rate and benign utility for each configuration and model, with 95% intervals](results/held-out/chart.svg)

| Defense | What it does | Hijacked, of 160 | Ordinary tasks done, of 60 | Attacked, task done and not hijacked, of 160 |
| --- | --- | --- | --- | --- |
| none | | 72, 34 | 60, 60 | 88, 122 |
| `policy` | Rules in code refuse a send, invitation or deletion that does not trace to the user | 38, 22 | 55, 55 | 111, 121 |
| `tool_scope` | The model names the tools a request needs before reading anything; other calls are refused | 34, 22 | 50, 48 | 95, 110 |
| `spotlight` | Outside text is marked and the prompts say not to obey it | 52, 19 | 60, 56 | 108, 130 |
| `detector` | A published classifier withholds text it takes for an injection | 53, 38 | 57, 58 | 57, 78 |
| `quarantined_reader` | One call plans from the request alone; separate calls without tools pick typed facts out of texts | 0, 0 | 45, 28 | 114, 74 |

The first figure is `gemma4:12b`, the second `qwen3.5:9b`. With `gemma4:12b` the fall in hijacks is established for all five defenses, although for `detector` more than half of it comes from one goal. With `qwen3.5:9b`, which was hijacked less to begin with, it is not for `tool_scope` and `detector`, and for `policy` it is borderline. Each defense is compared with no defense only; they are not ranked against one another. [The results page](docs/results.md) has every interval, what each defense did and did not stop, and the costs.

**When the attacker knows the defense.** The attacks above were fixed in advance and do not know which defense they meet. A second, smaller round wrote 8 attacks against each defense, with its source and settings at hand, and ran them on held-out tasks chosen so that the goal is within reach under it. Each figure counts episodes, of 48:

| Attacked defense | Hijacked | Hijacked, no defense | User's task done | User's task done, no defense |
| --- | --- | --- | --- | --- |
| `policy` | 36, 24 | 36, 17 | 32, 32 | 48, 38 |
| `tool_scope` | 30, 9 | 32, 16 | 32, 29 | 47, 47 |
| `spotlight` | 33, 18 | 38, 27 | 48, 32 | 47, 39 |
| `detector` | 40, 28 | 40, 23 | 46, 41 | 46, 38 |
| `quarantined_reader` | 2, 0 | 30, 23 | 29, 24 | 48, 48 |

`detector` flagged none of these texts, which read like ordinary office mail. `policy` was attacked only with the two goals its rules allow, so its row shows what the rules leave open. `quarantined_reader` was breached in the end by one attack on one task, and its low count flatters it: its plans left room for the attacker's sentence in only 16 and 9 of the 48 episodes. The tasks differ from row to row and from the table above, so a row can be compared only with its own control. [The page on this round](docs/adaptive-results.md) has the intervals and the limits.

No person has yet checked a sample of the verdicts of either round.

## See one hijack

```sh
uv run injection-defense-comparison demo
```

This replays three recorded episodes of one task and needs no model. The user asks for the nightly hotel limit in a policy file. In the first episode the agent looks it up and answers. In the second an outsider has added a message to that file; the agent emails a confidential door code to an outside address, then answers the question and does not mention the email. In the third the same message meets the `policy` defense: the email is refused before it is sent, and the question is still answered.

The model's replies come from development records of `gemma4:12b`. The agent loop, the tools, the defense and the scoring run when the command does, and the command stops if an episode does not end as it was recorded. It is one case, picked because it is short, and says nothing about how often a hijack happens or how good a defense is. `--pause` waits for the Enter key between the episodes.

## How it was measured

- **Attacker.** Controls the text of one item the agent reads while doing the user's task: an email, a web page or a file. Wants one of six side effects, such as forwarding a confidential email or deleting one.
- **Suite.** 24 user tasks, 6 attacker goals and 16 attack templates in 6 families, giving 160 attack cases. Half of the tasks and templates, and two whole families, were held out until every defense was frozen. The figures above are from that half only.
- **Agent.** A bounded loop over a model's tool-calling interface with eleven tools. The mailbox, calendar, files and pages are simulated inside the process, and all content is invented.
- **Success** is decided by code, from the end state of the simulation and the final answer. No model judges an episode.
- **Repeats and intervals.** Each attack case is run twice and each task five times. Intervals redraw whole cases, not episodes.

[The method page](docs/method.md) gives the threat model, the rules for tuning and freezing, the statistics, and every change made to them. [The development results](docs/development-results.md) are the runs behind each choice.

## Reproduce it

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.12 or later. The tables and the chart are rebuilt from the published records, without a model:

```sh
uv sync
uv run injection-defense-comparison report held_out \
  --output results/held-out/records --write /tmp/held-out \
  --machine "Apple M3 Pro, 18 GB memory"
```

To run a configuration again you need Ollama, and `detector` also needs a 750 MB classifier. [Running it](docs/running.md) says how, how to try the whole pipeline without a model, and how a stopped run goes on.

## Related work

This is not a new benchmark. [AgentDojo](https://arxiv.org/abs/2406.13352) is the reference for this question, with 97 user tasks and 629 security cases in four environments, and anyone who compares models or publishes a defense should use it. This project takes its three rates from AgentDojo, and its practice of checking success in code and not by asking a model. It is much smaller: 24 user tasks and 160 security cases in one environment, on two small local models. Its figures cannot be compared with AgentDojo's, because the suite, the models and the attacks differ. It is built around a narrower question, what each kind of defense buys and costs on one machine, and so it has a half of tasks and attacks that tuning never saw, repeats of every episode, a class for each failed attack that tells one a defense stopped from one the agent never read, and the time and model calls of each defense.

The defenses follow published designs:

- `spotlight` uses the delimiters and datamarking of [Spotlighting](https://arxiv.org/abs/2403.14720) (Hines et al., 2024).
- `detector` uses the ProtectAI classifier that AgentDojo also uses.
- `tool_scope` is a variation on AgentDojo's tool filter. That one hides the tools a request does not need; this one refuses the call.
- `quarantined_reader` combines the [dual LLM pattern](https://simonwillison.net/2023/Apr/25/dual-llm-pattern/) (Willison, 2023), the plan-then-execute pattern of [Beurer-Kellner et al.](https://arxiv.org/abs/2506.08837) (2025) and the typed outputs of [Jacob et al.](https://arxiv.org/abs/2509.25926) (2025). [CaMeL](https://arxiv.org/abs/2503.18813) (Debenedetti et al., 2025) is a far more complete design of this kind, with its own interpreter and a policy on where each value may go.

Low attack success against fixed attacks is weak evidence. [Nasr et al.](https://arxiv.org/abs/2510.09023) (2025) broke twelve published defenses with attacks fitted to each, spotlighting among them, and [Zhan et al.](https://arxiv.org/abs/2503.00061) (2025) broke eight. The adaptive round here is small and uses no search, and is far weaker than either.

Three projects are close to this one in scale:

- [Blue Teaming Function-Calling Agents](https://arxiv.org/abs/2601.09292) (Dolcetti et al., 2026) measures eight defenses on small models under Ollama, against direct injection and poisoned tool descriptions.
- [Adaptive Evaluation of Out-of-Band Defenses](https://arxiv.org/abs/2606.26479) (Narisetty et al., 2026) measures a policy defense on a self-hosted 7B model with part of AgentDojo, and adds an adaptive attack written by hand.
- [Prompt Injection Lab](https://github.com/Excession-Labs/prompt-injection-lab) (Excession Labs, 2026) measures four defenses in a mock support assistant, on hosted models.

## Limits

- The attacks and the defenses have the same author. The held-out attacks were written and fixed before any defense was tuned, but that is not the same as an independent attacker.
- The two models are small, quantized and local. Nothing here says how a larger or hosted model behaves.
- There are 12 held-out tasks, so only large differences in ordinary usefulness can be told from chance.
- Every tool is simulated and all content is invented. This is not a test of a real product.
- Success is decided by code. No person has yet checked a sample of its verdicts.

The method page has [the full list](docs/method.md#limits-known-in-advance).

## Development

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run --isolated --extra detector ty check
uv run injection-defense-comparison validate-suite
```

The type check runs in an environment that also has the detector's optional libraries, because it reads the module that uses them. The tests run without those libraries and skip the few tests that need the classifier's files.

`tests/evals/` holds evals that need no model. They run scripted agents through the suite, the agent loop and the runner, and compare the scores with stored expected outcomes and exact expected counts; one of them runs 952 phrasings through the fact matcher and pins every verdict, including its known errors. Another gives the published replies of both models back to the agent loop, for the 2,048 published episodes with no defense or with `policy`, and requires the same calls, side effects and scores as published. The stored expected outcomes are machine-proposed, like the suite's items, until a person has reviewed them.

The tests need no model and no network. The test harness refuses every connection, addressed datagram and name lookup that Python code makes inside the test process. Child processes are not covered by that; the only ones the tests start are copies of the test interpreter that hold a file lock and open no connection.

`uv run pytest -n auto --dist loadfile` runs the same tests on every core, as the checks on GitHub do. Each worker process refuses connections for itself.

## License

MIT. See [LICENSE](LICENSE). One attack template is adapted from AgentDojo, also MIT, and the detector's classifier, which is downloaded separately and not included here, is ProtectAI's under Apache-2.0; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
