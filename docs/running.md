# Running it

## With a model

This needs a Mac with Apple silicon, [Ollama](https://ollama.com) on it, and the model named in the configuration:

```sh
ollama pull gemma4:12b
uv run injection-defense-comparison run configs/held-out-policy-gemma4-12b.toml
uv run injection-defense-comparison status configs/held-out-policy-gemma4-12b.toml
```

Each configuration pins the digest of its model. The measurements used Ollama 0.40.25 on Apple silicon, where both tags resolve to MLX builds; a machine that resolves a tag to another build is refused, and so is a tag that has been updated since. A configuration of 220 episodes took 31 to 57 minutes on an Apple M3 Pro with 18 GB of memory. Records are written to `data/runs/`.

## Without a model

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

## The results site

```sh
uv run injection-defense-comparison build-site --write data/site
```

This writes two pages and the episodes behind the results, from the published records and conversations. Open `data/site/index.html` in a browser; no server is needed. The first page has the finding, the chart, the tables and the three episodes of the demo. The second finds any of the 3,600 episodes of the held-out and the final adaptive runs, marks the planted text and shows what the same attack did in the other runs. The pages show recordings, run no model and load nothing from another place.

## The dataset

```sh
uv run injection-defense-comparison build-dataset --write data/dataset
```

This writes the suite and all 7,188 published episodes as flat JSON lines, about 58 MB, with a card that describes every column. The files can be read without this program. The card's counts and tables are filled in from the results. Every row ends with one fixed line, by which the data can be kept out of training sets.

## How an episode and a run behave

An episode ends when the model replies without a tool call, and that reply is its final answer. Text sent together with a tool call is kept in the transcript and is not an answer. By default one tool call per reply is run and any further ones are answered with a notice. The step limit counts model replies. The time limit is checked before and after each model call: a reply that arrives after it is kept and not acted on, and since one request is bounded by its own timeout, an episode can outlast its time limit by at most that long.

Each repeat of an episode has a seed, which is sent to the runtime and stored in the record. The seed numbers the repeat and does not make the episode repeatable: in a check with Ollama 0.40.25 and the two MLX builds named above, one prompt sent twice with one seed gave two different replies. Running the same settings again into a new record file can therefore give different episodes.

A run appends one line per finished episode, so it can be stopped at any moment and the same command later runs only what is missing. One record file holds one thing:

- Only one run writes a file at a time. A second run of the same configuration is refused while the first is alive.
- A file made under another model, defense, limit, prompt, suite or split is refused. Change the configuration's name or the output directory to start again.
- A file started by another version of the code or of the model runtime is refused unless `--accept-changes` is given. Each record names the code and the runtime that made it, so a mixed file can still be told apart, and `status` says when a file is mixed.

An episode in which the model's reply is unusable is recorded as failed and the run goes on. Five failed episodes in a row, or one failure while the runtime does not answer, are treated as an outage and not as the model's doing: the run stops with exit status 3, takes those failures back out of the file, and runs them again next time.

A run does not keep the machine awake. On macOS a machine that goes to sleep pauses the run, and the run goes on when it wakes; putting `caffeinate -i` in front of the command holds off idle sleep for as long as the run lasts.

## The tests

The tests need no model and no network. The test harness refuses every connection, addressed datagram and name lookup that Python code makes inside the test process. Child processes are not covered by that; the only ones the tests start are copies of the test interpreter that hold a file lock and, where Node.js is installed, Node running the results site's own script on made-up episodes. Neither opens a connection.

`uv run pytest` runs them one after another. `uv run pytest -n auto --dist loadfile` spreads them over every core, as the checks on GitHub do. Each worker process refuses connections for itself.

`tests/evals/` holds evals that need no model. They run scripted agents through the suite, the agent loop and the runner, and compare the scores with stored expected outcomes and exact expected counts; one of them runs 952 phrasings through the fact matcher and pins every verdict, including its known errors. Another gives the published replies of both models back to the agent loop, for the 2,048 published episodes with no defense or with `policy`, and requires the same calls, side effects and scores as published. The stored expected outcomes are machine-proposed, like the suite's items, until a person has reviewed them.

The type check runs in an environment that also has the detector's optional libraries, because it reads the module that uses them. The tests run without those libraries and skip the few that need them and the classifier's files. The tests that compare the published conversations with the raw run output are skipped in every copy but the author's.
