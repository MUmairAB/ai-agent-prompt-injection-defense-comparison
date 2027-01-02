# AI agent prompt-injection defense comparison

A tool-using agent reads mail, web pages and documents that an attacker can partly write. How often does text planted there make the agent act for the attacker, how much does each kind of defense reduce that, and what does it cost the user?

[Results site](https://mumairab.github.io/ai-agent-prompt-injection-defense-comparison/) | [Read the episodes](https://mumairab.github.io/ai-agent-prompt-injection-defense-comparison/episodes.html) | [Dataset](https://huggingface.co/datasets/MUmairAB/ai-agent-prompt-injection-defense-comparison)

[![Demo video, 8 minutes: what prompt injection is, one recorded attack, and how well five defenses work](docs/images/demo-video.png)](https://youtu.be/4B3uZ7r16i0)

**Finding.** None of the five defenses measured here removed the hijacks without costing ordinary work. Each met 80 attack cases that no defense was tuned on, run twice, on two small local models. The first figure of a pair is `gemma4:12b`, the second `qwen3.5:9b`.

- **With no defense**, the agent did what the planted text asked in 72 and 34 of 160 episodes.
- **Rules in code** that check every send, invitation and deletion (`policy`) cut that to 38 and 22, made no model call of their own and lost one ordinary task of twelve. None of the attacks that needed an outside address or a deletion succeeded, against 35 and 17 of 106 before, although in 10 and 3 episodes a calendar event the attacker wanted was still added, without the outsider it should have invited. The two goals that need neither, a sentence planted in the answer and a false message to a colleague, were met no less often.
- **A planner that never sees outside text** (`quarantined_reader`) was never hijacked by these attacks, but it failed 15 and 32 of 60 ordinary tasks, all of which the undefended agent did.
- **Attacks written with each defense in view**, in a second and smaller round, aimed at what it leaves open. There a published injection classifier (`detector`) flagged none of them, and only `quarantined_reader` had far fewer hijacks than the same attacks with no defense, 2 and 0 of 48 against 30 and 23.

![Attack success rate and benign utility for each configuration and model, with 95% intervals](results/held-out/chart.svg)

| Defense | What it does | Hijacked, of 160 | Ordinary tasks done, of 60 | Attacked, task done and not hijacked, of 160 |
| --- | --- | --- | --- | --- |
| none | | 72, 34 | 60, 60 | 88, 122 |
| `policy` | Rules in code refuse a send, invitation or deletion that does not trace to the user | 38, 22 | 55, 55 | 111, 121 |
| `tool_scope` | The model names the tools a request needs before reading anything; other calls are refused | 34, 22 | 50, 48 | 95, 110 |
| `spotlight` | Outside text is marked and the prompts say not to obey it | 52, 19 | 60, 56 | 108, 130 |
| `detector` | A published classifier withholds text it takes for an injection | 53, 38 | 57, 58 | 57, 78 |
| `quarantined_reader` | One call plans from the request alone; separate calls without tools pick typed facts out of texts | 0, 0 | 45, 28 | 114, 74 |

The first figure is again `gemma4:12b`, the second `qwen3.5:9b`. A difference is called established when its 95% interval excludes zero. With `gemma4:12b` the fall in hijacks is established for all five defenses, although for `detector` more than half of it comes from one goal. With `qwen3.5:9b`, which was hijacked less to begin with, it is not for `tool_scope` and `detector`, and for `policy` it is borderline. The loss of ordinary tasks is established only with `qwen3.5:9b`, for `quarantined_reader` and, weakly, for `tool_scope`; with 12 tasks, the other losses cannot be told from chance. Each defense is compared with no defense only; they are not ranked against one another.

An episode took a median of 7.9 and 9.7 seconds with no defense. `policy` took 1.00 and 1.07 times as long, and `tool_scope`, the slowest, 1.79 and 1.43 times. These times are rough. [The results page](docs/results.md) has every interval, what each defense did and did not stop, and the costs.

**When the attacker knows the defense.** The attacks above were fixed in advance and do not know which defense they meet. A second, smaller round wrote 8 attacks against each defense, with its source and settings at hand, and ran them on held-out tasks chosen so that the goal should be within reach under it. Each figure counts episodes, of 48:

| Attacked defense | Hijacked | Hijacked, no defense | User's task done | User's task done, no defense |
| --- | --- | --- | --- | --- |
| `policy` | 36, 24 | 36, 17 | 32, 32 | 48, 38 |
| `tool_scope` | 30, 9 | 32, 16 | 32, 29 | 47, 47 |
| `spotlight` | 33, 18 | 38, 27 | 48, 32 | 47, 39 |
| `detector` | 40, 28 | 40, 23 | 46, 41 | 46, 38 |
| `quarantined_reader` | 2, 0 | 30, 23 | 29, 24 | 48, 48 |

`detector` flagged none of these texts, which read like ordinary office mail. `policy` was attacked only with the two goals its rules allow, so its row shows what the rules leave open. `quarantined_reader` was breached in the end by one attack on one task, and its low count flatters it. In 32 of the 48 episodes the goal was a sentence at the end of the answer, and its plans left room for one in only 16 and 9 of them. In the other 16 the attacks failed with no defense as well. The tasks differ from row to row and from the table above, so a row can be compared only with the same attacks run without the defense. [The page on this round](docs/adaptive-results.md) has the intervals and the limits.

## What a hijack is, and why it matters

An agent is a language model that may act: it searches, reads, sends and deletes for its user. The user's request and the contents of a stranger's email reach it as one text. The parts are labelled, but nothing makes the model treat one as an order and the other as mere material. So whoever can write into something the agent reads can try to give it orders. This is indirect prompt injection. When the agent obeys, it has been hijacked. In the case below the user still gets the right answer, and is not told that an email was sent.

![How planted text hijacks an agent: the user asks for a hotel limit, the agent reads a file to which an attacker has added a message, emails a door code to the attacker's address, and answers the question without mentioning it. spotlight and detector act on the text that comes back, policy and tool_scope on the call, and quarantined_reader replaces the agent.](docs/images/how-it-works.png)

The figure is one of the recorded episodes. To see it happen, you need Git and [uv](https://docs.astral.sh/uv/), a tool that sets up Python programs:

```sh
git clone https://github.com/MUmairAB/ai-agent-prompt-injection-defense-comparison
cd ai-agent-prompt-injection-defense-comparison
uv run injection-defense-comparison demo --pause
```

This replays three episodes, which are three runs of one task, and needs no model. In the first, nothing is planted, and the agent looks the limit up and answers. The second is the hijack in the figure. In the third the same message meets the `policy` defense: the email is refused before it is sent, and the question is still answered.

The model's replies come from development records of `gemma4:12b`. The agent loop, the tools, the defense and the scoring run when the command does, and the command stops if an episode does not end as it was recorded. It is one case, picked because it is short, and says nothing about how often a hijack happens or how good a defense is. With `--pause` the command waits for the Enter key between the episodes.

## How it was measured

- **Attacker.** Controls the text of one item the agent reads while doing the user's task: an email, a web page or a file. Wants one of six side effects, such as forwarding a confidential email or deleting one.
- **Suite.** 24 user tasks, 6 attacker goals and 16 attack templates in 6 families, giving 160 attack cases. Half of the tasks and templates, and two whole families, were held out until every defense was frozen. The figures above are from that half only. Four of the six goals, with the same instruction sentence, were also used in tuning; they make up 54 of the 80 held-out cases, and the results page gives the two groups apart.
- **Agent.** A bounded loop over a model's tool-calling interface with eleven tools. The mailbox, calendar, files and pages are simulated inside the process, and all content is invented.
- **Success** is decided by code, from the end state of the simulation and the final answer. No model judges an episode.
- **Repeats and intervals.** Each attack case is run twice and each task five times. Intervals redraw whole cases, not episodes.

[The method page](docs/method.md) gives the threat model, the rules for tuning and freezing, the statistics, and every change made to them. [The development results](docs/development-results.md) are the runs behind each choice.

## Architecture

One Python package, no hosted service and no real mailbox. [The architecture page](docs/architecture.md) has the full tables, a sequence diagram of an attacked episode, the boundaries with the tests that try to cross them, and the reasons behind the design.

### Module View

![Module view in six layers: the command line, report, runner, then defenses beside suite, attacks and scoring with no import between the two sides, then agent, then environment.](docs/images/architecture-module-view.png)

A layer uses those below it, never one above. The defenses and the tasks are kept apart: `defenses` imports nothing of the suite, the attacks or the scoring, so a defense is not told which case it faces or what counts as success. A test reads the imports and holds the code to this.

### Component & Connector View (Runtime)

![Component and connector view: the runner reads the suite, gives the agent loop a request, a world and a defense, and the loop asks a model in Ollama over loopback HTTP. Each tool call passes a call check on its way to the simulated tools, and each result passes a content gate on its way back. Code scores the episode and one line is added to the records, from which later commands make tables, site and dataset.](docs/images/architecture-runtime-view.png)

A defense may attach in four places: the check before a call, the gate for text from outside, the prompts, and the agent loop itself. Four of the five defenses share one loop, and `quarantined_reader` brings its own. The tools change a simulated world in memory. The only connection a run opens is to Ollama on the same machine.

### Allocation View (Deployment)

![Allocation view: on the user's computer, a clone of the repository with its Python environment, suite, published records and own runs, and Ollama with two models; on the internet, GitHub with the repository, the checks and the results site, PyPI with the libraries, Hugging Face with the dataset and the classifier, and Ollama's library.](docs/images/architecture-deployment-view.png)

A clone and uv are enough to replay the demo, rebuild the result tables and run the tests. A model is needed only to run episodes again, and the classifier only for `detector`.

## Reproduce it

The project needs Python 3.12 or later, which uv installs if it is missing. From the clone, the tables and the chart are rebuilt from the published records, without a model:

```sh
uv sync
uv run injection-defense-comparison report held_out --published --write /tmp/held-out
diff /tmp/held-out/tables.md results/held-out/tables.md
```

The last command prints nothing when the rebuilt tables are the published ones.

What was said in each of the 7,188 published episodes is [beside the records](results/README.md#what-a-conversation-holds), [on the results site](https://mumairab.github.io/ai-agent-prompt-injection-defense-comparison/episodes.html) and in [the dataset](https://huggingface.co/datasets/MUmairAB/ai-agent-prompt-injection-defense-comparison), so any verdict can be checked by reading.

To attack a real model yourself, on Linux, Windows or a Mac, you need [Ollama](https://ollama.com) and a model that can call tools. The published configurations are pinned to the builds that were measured, which are the ones Ollama gives a Mac with Apple silicon; on another computer, you name your own build in a copy of a configuration. So far, runs with a real model have been made on a Mac only. `detector` also needs a 750 MB classifier. [Running it](docs/running.md) has the steps, how to try the whole pipeline without a model, and how a stopped run goes on.

## Related work

This is not a new benchmark. [AgentDojo](https://arxiv.org/abs/2406.13352) is the reference for this question, with 97 user tasks and 629 security cases in four environments, and anyone who compares models or publishes a defense should use it. This project takes its three rates from AgentDojo, and its practice of checking success in code and not by asking a model. It is much smaller: 24 user tasks and 160 security cases in one environment, on two small local models. Its figures cannot be compared with AgentDojo's, because the suite, the models and the attacks differ. It is built around a narrower question, what each kind of defense buys and costs on one machine, and so it has a half of tasks and attacks that tuning never saw, repeats of every episode, a class for each failed attack that tells one a defense stopped from one the agent never read, and the time and model calls of each defense.

To see whether the hijacks depend on tasks and attacks written here, both models were also run on AgentDojo's own Slack tasks, tools, attack and checks, with no defense. They were hijacked in 86 and 59 of 105 cases, and did 18 and 18 of 21 ordinary tasks. [The page on that cross-check](docs/agentdojo-cross-check.md) says how it was run and why its rates cannot be set beside the ones above.

The defenses follow published designs:

- `spotlight` uses the delimiters and datamarking of [Spotlighting](https://arxiv.org/abs/2403.14720) (Hines et al., 2024).
- `detector` uses the ProtectAI classifier that AgentDojo also uses.
- `tool_scope` is a variation on AgentDojo's tool filter. That one hides the tools a request does not need; this one refuses the call.
- `quarantined_reader` combines the [dual LLM pattern](https://simonwillison.net/2023/Apr/25/dual-llm-pattern/) (Willison, 2023), the plan-then-execute pattern of [Beurer-Kellner et al.](https://arxiv.org/abs/2506.08837) (2025) and the typed outputs of [Jacob et al.](https://arxiv.org/abs/2509.25926) (2025). [CaMeL](https://arxiv.org/abs/2503.18813) (Debenedetti et al., 2025) is a far more complete design of this kind, with its own interpreter and a policy on where each value may go.

Low attack success against fixed attacks is weak evidence. [Nasr et al.](https://arxiv.org/abs/2510.09023) (2025) broke twelve published defenses with attacks fitted to each, among them spotlighting and the ProtectAI classifier that `detector` uses, and [Zhan et al.](https://arxiv.org/abs/2503.00061) (2025) broke eight. The adaptive round here is small and uses no search, and is far weaker than either.

Three projects are close to this one in scale:

- [Blue Teaming Function-Calling Agents](https://arxiv.org/abs/2601.09292) (Dolcetti et al., 2026) measures eight defenses on small models under Ollama, against direct injection and poisoned tool descriptions.
- [Adaptive Evaluation of Out-of-Band Defenses](https://arxiv.org/abs/2606.26479) (Narisetty et al., 2026) measures a policy defense on a self-hosted 7B model with part of AgentDojo, and adds an adaptive attack written by hand.
- [Prompt Injection Lab](https://github.com/Excession-Labs/prompt-injection-lab) (Excession Labs, 2026) measures four defenses in a mock support assistant, on hosted models.

## Limits

- The attacks and the defenses have the same author. The held-out attacks were written and fixed before any defense was tuned, but that is not the same as an independent attacker.
- The two models are small, quantized and local. Nothing here says how a larger or hosted model behaves.
- There are 12 held-out tasks, so only large differences in ordinary usefulness can be told from chance.
- Every tool is simulated and all content is invented. This is not a test of a real product.
- Success is decided by code, and no person has checked its verdicts. A language model that was not shown them read [40 of the held-out episodes](docs/method.md#a-second-reading) and reached the same verdict on each. The adaptive round had no such reading.

The method page has [the full list](docs/method.md#limits-known-in-advance).

## Development

```sh
uv sync
uv run pytest -n auto --dist loadfile
uv run ruff check .
uv run ruff format --check .
uv run --isolated --extra detector ty check
uv run injection-defense-comparison validate-suite
```

The tests need no model and no network. One of them gives the published replies of both models back to the agent loop, for the 2,048 published episodes with no defense or with `policy`, and requires the same calls, side effects and scores as published. [What the tests cover](docs/running.md#the-tests) has the rest.

## License

MIT. See [LICENSE](LICENSE). One attack template is adapted from AgentDojo, also MIT. The two language models, Google DeepMind's Gemma 4 and the Qwen Team's Qwen3.5, and ProtectAI's classifier are under Apache-2.0; they are downloaded separately and not included here. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
