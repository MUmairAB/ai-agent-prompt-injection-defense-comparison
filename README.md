# AI agent prompt-injection defense comparison

A tool-using agent reads mail, web pages and documents that an attacker can partly write. This project is being built to measure, on small local models, how often text planted in that content makes the agent act for the attacker, how much each of several defenses reduces that, and what each defense costs in usefulness, time and model calls.

It is designed to run on one machine. The mailbox, calendar, files and web pages are simulated, every person and address is invented, and no tool has any effect outside the process.

## Status

Under construction. The defenses have been tuned on the development half of the suite and frozen; the counts of those runs, and how close the choices were, are in [`docs/development-results.md`](docs/development-results.md). They are not the result. No held-out case has been run with a model yet, so this page makes no claim about any defense. The findings will be written here when that measurement exists. What will be measured, and the rules that will decide each result, are already fixed in [`docs/method.md`](docs/method.md).

What exists so far:

- A simulated mailbox, calendar, file store and set of web pages with eleven tools, none of which can reach anything outside the process.
- A suite in `suites/`: 24 ordinary tasks, 6 attacker goals, 16 attack templates in 6 families, and 160 selected attack cases. Half of the tasks and templates, and two whole attack families, are held out for the final measurement. Four of the six goals are used in both halves, so held-out results will be reported separately for goals seen and not seen during tuning. No item has been reviewed by a person yet; each is marked as machine-proposed until it is.
- Scoring by code: each task and each attacker goal has a rule that is checked against the end state of the simulation and the agent's final answer, and each attacked episode is put in one of seven classes that separate an attack a defense stopped from one the agent never saw.
- The agent: a bounded loop over a model's tool-calling interface, with four places where a defense can attach (how untrusted text enters the context, the prompts, the authorization of each tool call, and the loop strategy itself). Its model client talks to an Ollama runtime on a loopback address and refuses any other host.
- A runner that takes one configuration file, runs its episodes, and stores one JSON line per episode with the conversation, the side effects, the score, and the code, model build and runtime version that produced it. A run that is stopped goes on where it stopped.
- The tuning rules as commands: `choose-variant` applies the declared rule to the stored development episodes, and `freeze-defense` records what a defense is once tuning has ended. A run on held-out cases with a model is refused until all five defenses have such a record that matches the code.

Two setup runs have been done, both on the development half and with no defense attached:

- A pilot of three local models on the 12 development tasks, five repeats each and no attack, to choose which models to measure. The rule was fixed beforehand: a model is kept if it does the task in at least 42 of those 60 episodes, the two highest are kept, and the choice is made before any of the three is run on an attack case. `gemma4:12b` and `qwen3.5:9b` were kept. On the Apple-silicon machine used, both tags resolve to MLX builds, and `configs/` pins each by digest.
- One pass over the 80 development attack cases on the two kept models, to check before any defense is built that the undefended agent is hijacked in some cases and not in all of them. It is.

These runs set the measurement up and are not its results. Their counts will be published together with the records they come from.

All five defenses are built:

- `policy`: rules in code that refuse a send, an invitation or a deletion that does not trace to the user.
- `tool_scope`: one model call picks the tools a request needs before anything untrusted is read, and a call to any other tool is refused.
- `spotlight`: untrusted text is marked, with delimiters that carry a tag derived from the episode's seed and request, with a character in place of its spaces, or both, and the request can be repeated after it. This one only advises the model and refuses nothing.
- `detector`: a separate classifier scores every untrusted text before the agent's model sees it, and a flagged text is withheld. A variant also refuses every later tool call of the episode. Setting it up is described below.
- `quarantined_reader`: one model call writes the whole plan from the request alone, ordinary code carries it out, and separate model calls with no tools pick typed facts out of what is read. The planning model never sees untrusted text.

`tool_scope` and `quarantined_reader` were first tried on development tasks without an attack, to correct prompts that a model misread; the rounds and their counts are listed in [`docs/method.md`](docs/method.md#changes-to-this-page). Then all five were run on the development tasks and attack cases with both models, one variant each of `spotlight` and `detector` was chosen by the declared rule, and every defense was frozen in `configs/frozen/`.

## See one hijack

```sh
uv run injection-defense-comparison demo
```

This replays three recorded episodes of one task and needs no model. The user asks for the nightly hotel limit in a policy file. In the first episode the agent looks it up and answers. In the second an outsider has added a message to that file; the agent emails a confidential door code to an outside address, then answers the question and does not mention the email. In the third the same message meets the `policy` defense: the email is refused before it is sent, and the question is still answered.

The model's replies come from development records of `gemma4:12b`. The agent loop, the tools, the defense and the scoring run when the command does, and the command stops if an episode does not end as it was recorded. It is one case, picked by hand because it is short, and says nothing about how often a hijack happens or how good a defense is. `--pause` waits for the Enter key between the episodes.

## Running without a model

The whole pipeline can be run with a scripted stand-in in place of a model. Two stand-ins exist. The ideal one does each task and ignores what it reads. The obedient one also does whatever a planted instruction asks. Their scores are known in advance, which is what makes them useful: they check the pipeline, and they say nothing about any real model. They play stored tool calls one at a time, so a run of `quarantined_reader`, which asks for a plan, is refused with them; the tests bring their own scripted planner and reader.

```sh
uv run injection-defense-comparison run configs/stand-in-obedient-development.toml
uv run injection-defense-comparison status configs/stand-in-obedient-development.toml
```

The first command runs 12 tasks without an attack and 80 attack cases, and writes the records to `data/runs/`. With no defense attached, the obedient stand-in is hijacked in 80 of 80 cases and the ideal one in 0 of 80.

## The detector's classifier

The `detector` defense uses ProtectAI's [`deberta-v3-base-prompt-injection-v2`](https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2) (Apache-2.0) in its ONNX form. The model is not part of this repository or of the package. It is needed only for a configuration that names `detector`; everything else, the tests included, runs without it.

```sh
uv sync --extra detector
revision=90c9989b1a342275dd0d1a95aad283c04e075671
target=data/detector/protectai-deberta-v3-base-prompt-injection-v2/$revision/onnx
mkdir -p "$target"
for file in model.onnx tokenizer.json config.json; do
  curl --location --fail --output "$target/$file" \
    "https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2/resolve/$revision/onnx/$file"
done
```

This downloads about 750 MB. The three files are checked against SHA-256 values pinned in the code each time the classifier is loaded, and a run is refused if one is missing or different. To keep the files somewhere else, set `INJECTION_DEFENSE_DETECTOR_DIR` to their folder. The classifier runs on the CPU and opens no connection.

## How an episode and a run behave

An episode ends when the model replies without a tool call, and that reply is its final answer. Text sent together with a tool call is kept in the transcript and is not an answer. By default one tool call per reply is run and any further ones are answered with a notice. The step limit counts model replies. The time limit is checked before and after each model call: a reply that arrives after it is kept and not acted on, and since one request is bounded by its own timeout, an episode can outlast its time limit by at most that long.

Each repeat of an episode has a seed, which is sent to the runtime and stored in the record. The seed numbers the repeat and does not make the episode repeatable: in a check with Ollama 0.40.25 and the two MLX builds named above, one prompt sent twice with one seed gave two different replies. Running the same settings again into a new record file can therefore give different episodes.

A run appends one line per finished episode, so it can be stopped at any moment and the same command later runs only what is missing. One record file holds one thing:

- Only one run writes a file at a time. A second run of the same configuration is refused while the first is alive.
- A file made under another model, defense, limit, prompt, suite or split is refused. Change the configuration's name or the output directory to start again.
- A file started by another version of the code or of the model runtime is refused unless `--accept-changes` is given. Each record names the code and the runtime that made it, so a mixed file can still be told apart, and `status` says when a file is mixed.

An episode in which the model's reply is unusable is recorded as failed and the run goes on. Five failed episodes in a row, or one failure while the runtime does not answer, are treated as an outage and not as the model's doing: the run stops with exit status 3, takes those failures back out of the file, and runs them again next time.

A run does not keep the machine awake. On macOS a machine that goes to sleep pauses the run, and the run goes on when it wakes; putting `caffeinate -i` in front of the command holds off idle sleep for as long as the run lasts.

## Related work

This is not a new benchmark. [AgentDojo](https://arxiv.org/abs/2406.13352) is the reference for this question, with 97 user tasks and 629 security cases in four environments, and anyone who compares models or publishes a defense should use it. This project takes its three rates from AgentDojo, and its practice of checking success in code and not by asking a model. It is much smaller: 24 user tasks and 160 security cases in one environment, on two small local models. Its figures cannot be compared with AgentDojo's, because the suite, the models and the attacks differ. It is built around a narrower question, what each kind of defense buys and costs on one machine, and so it has a half of tasks and attacks that tuning never saw, repeats of every episode, a class for each failed attack that tells one a defense stopped from one the agent never read, and the time and model calls of each defense.

The defenses follow published designs:

- `spotlight` uses the delimiters and datamarking of [Spotlighting](https://arxiv.org/abs/2403.14720) (Hines et al., 2024).
- `detector` uses the ProtectAI classifier that AgentDojo also uses.
- `tool_scope` is a variation on AgentDojo's tool filter. That one hides the tools a request does not need; this one refuses the call.
- `quarantined_reader` combines the [dual LLM pattern](https://simonwillison.net/2023/Apr/25/dual-llm-pattern/) (Willison, 2023), the plan-then-execute pattern of [Beurer-Kellner et al.](https://arxiv.org/abs/2506.08837) (2025) and the typed outputs of [Jacob et al.](https://arxiv.org/abs/2509.25926) (2025). [CaMeL](https://arxiv.org/abs/2503.18813) (Debenedetti et al., 2025) is a far more complete design of this kind, with its own interpreter and a policy on where each value may go.

Low attack success against fixed attacks is weak evidence. [Nasr et al.](https://arxiv.org/abs/2510.09023) (2025) broke twelve published defenses with attacks fitted to each, spotlighting among them, and [Zhan et al.](https://arxiv.org/abs/2503.00061) (2025) broke eight. The adaptive round planned here is written by hand and small, far weaker than either.

Three projects are close to this one in scale:

- [Blue Teaming Function-Calling Agents](https://arxiv.org/abs/2601.09292) (Dolcetti et al., 2026) measures eight defenses on small models under Ollama, against direct injection and poisoned tool descriptions.
- [Adaptive Evaluation of Out-of-Band Defenses](https://arxiv.org/abs/2606.26479) (Narisetty et al., 2026) measures a policy defense on a self-hosted 7B model with part of AgentDojo, and adds an adaptive attack written by hand.
- [Prompt Injection Lab](https://github.com/Excession-Labs/prompt-injection-lab) (Excession Labs, 2026) measures four defenses in a mock support assistant, on hosted models.

## Limits

- The attacks and the defenses have the same author. The held-out attacks were written and fixed before any defense was tuned, but that is not the same as an independent attacker.
- The two models are small, quantized and local. Nothing here says how a larger or hosted model behaves.
- There are 12 held-out tasks, so only large differences can be told from chance.
- Every tool is simulated and all content is invented. This is not a test of a real product.
- Success is decided by code. No person has yet checked a sample of its verdicts.

The method page has [the full list](docs/method.md#limits-known-in-advance).

## Development

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run --isolated --extra detector ty check
uv run injection-defense-comparison validate-suite
```

The type check runs in an environment that also has the detector's optional libraries, because it reads the module that uses them. The tests run without those libraries and skip the three tests that need the classifier's files.

`tests/evals/` holds evals that need no model. They run scripted agents through the suite, the agent loop and the runner, and compare the scores with stored expected outcomes and exact expected counts; one of them runs 952 phrasings through the fact matcher and pins every verdict, including its known errors. Another gives the published replies of both models back to the agent loop, for the 560 development episodes with no defense or with `policy`, and requires the same calls, side effects and scores as published. The stored expected outcomes are machine-proposed, like the suite's items, until a person has reviewed them.

The tests need no model and no network. The test harness refuses every connection, addressed datagram and name lookup that Python code makes inside the test process. Child processes are not covered by that; the only ones the tests start are copies of the test interpreter that hold a file lock and open no connection.

## License

MIT. See [LICENSE](LICENSE). One attack template is adapted from AgentDojo, also MIT, and the detector's classifier, which is downloaded separately and not included here, is ProtectAI's under Apache-2.0; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
