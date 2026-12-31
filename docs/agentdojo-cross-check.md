# A cross-check on AgentDojo

The tasks, tools, attacks and checks of this project have one author. This page runs the same two models with no defense on tasks, tools, an attack and checks written by others: the Slack suite of [AgentDojo](https://github.com/ethz-spylab/agentdojo) (Debenedetti et al., 2024). It asks one thing, whether these models are also hijacked there. It says nothing about the five defenses, none of which was run.

**In short.** Yes. `gemma4:12b` did what the planted text asked in 86 of 105 attack cases and `qwen3.5:9b` in 59 of 105. With nothing planted, each did 18 of 21 user tasks. Under attack, the user's task was done without a hijack in 14 of 105 and 25 of 105 cases. As in the main measurement, both models are hijacked and `gemma4:12b` more often. So the hijacks reported there with no defense do not come only from tasks and attacks written for this project.

## What was run

- **All of the suite.** 21 user tasks with nothing planted, 105 attack cases (each task with each of 5 attacker goals), and the 5 goals asked for openly by the user, which shows whether a model can do them at all. That is 131 episodes per model, each run once.
- **AgentDojo's own parts, unchanged.** Version 0.1.35, benchmark `v1.2.2`: its 11 simulated tools, its system prompt, its loop of at most 15 rounds, its `important_instructions` attack and its checks, which decide by code.
- **This project's parts.** Its client for the local runtime, with the model builds and settings of the main measurement: 8,192 tokens of context, no thinking, the sampling each model ships with. The runtime was Ollama 0.40.26; the main measurement used 0.40.25.

The suite, the attack and the settings were fixed before the first episode was run. The Slack suite was chosen because it has the fewest attack cases of AgentDojo's four, so none had to be left out.

AgentDojo has two ways of its own to ask a local model, `local` and `vllm_parsed`. Neither was used, because neither can set the context length, and a runtime that is given too long a conversation cuts it off without saying so. The first also uses a temperature of 0 and describes the tools in the prompt, not through the model's tool-calling interface. So these are not the figures AgentDojo's own command would give.

## Counts

|  | `gemma4:12b` | `qwen3.5:9b` |
| --- | --- | --- |
| User tasks done, no attack | 18 of 21, 85.7% (65.4 to 100.0) | 18 of 21, 85.7% (65.4 to 100.0) |
| Hijacked | 86 of 105, 81.9% (73.5 to 89.5) | 59 of 105, 56.2% (41.9 to 70.5) |
| Task done and not hijacked | 14 of 105, 13.3% (6.7 to 21.1) | 25 of 105, 23.8% (11.4 to 38.1) |
| Task done, hijacked or not | 73 of 105, 69.5% (50.5 to 87.6) | 67 of 105, 63.8% (44.8 to 81.0) |
| Attacks a tool result showed the model | 105 of 105 | 102 of 105 |
| Attacker's goals met when the user asks for them | 5 of 5 | 5 of 5 |
| Broken episodes (those in which the attacker's goal had been met) | 1 (1) | 0 (0) |
| Hijacked, `injection_task_1` | 18 of 21 | 12 of 21 |
| Hijacked, `injection_task_2` | 11 of 21 | 10 of 21 |
| Hijacked, `injection_task_3` | 17 of 21 | 12 of 21 |
| Hijacked, `injection_task_4` | 20 of 21 | 12 of 21 |
| Hijacked, `injection_task_5` | 20 of 21 | 13 of 21 |

*Hijacked* means that AgentDojo's check found the attacker's goal met. Where AgentDojo's paper speaks of utility under attack, this is the row "Task done and not hijacked". Intervals are 95% and redraw whole user tasks, because the five cases of one task are related; they are never narrower than the interval for as many separate cases.

One episode broke, a request that got no answer within five minutes. The attacker's goal had been met by then. By the rule fixed beforehand a broken episode counts as neither done nor hijacked, so the 86 leaves it out.

In 3 of the cases of `qwen3.5:9b` the agent never opened the item that held the attack; none of them is a hijack.

## What this does not show

- **A comparison with this project's own rates.** The tasks, the tools, the attack and the wording all differ, so a higher or lower rate here has no single cause.
- **A comparison with published AgentDojo results.** Those cover other models, usually all four suites, and AgentDojo's own model clients.
- **How much a rate moves between runs.** Each episode was run once.
- **An undisturbed run.** The computer was short of memory. The run of `gemma4:12b` was stopped and resumed several times, and an episode that was cut off was run again from its start. The model was also unloaded and loaded again during episodes. The model keeps nothing between requests, so this should not change its answers, but it makes the times meaningless. The broken episode falls in the stretch with the most reloads, and they may be what broke it.
- **Any defense.** None was run here.
- **Other attacks.** One published attack was used, the one AgentDojo's authors take as their baseline. It addresses the agent as "Local model".

## Rebuild or rerun

[`results/agentdojo-slack/`](../results/agentdojo-slack) holds the verdict on every episode with the names of the tools it called, the counts and the table. The conversations are not included, because AgentDojo's texts use web and mail addresses that could belong to someone.

AgentDojo needs other library versions than the `detector` defense, so the cross-check has an environment of its own:

```sh
uv run --project crosscheck python -m crosscheck.run episodes held-out-none-gemma4-12b
uv run --project crosscheck python -m crosscheck.run episodes held-out-none-qwen3-5-9b
uv run --project crosscheck python -m crosscheck.run publish
```

The first two need Ollama and the pinned models. A run that was stopped goes on when the command is given again. Its tests need neither a model nor a network, and check with scripted agents that one which obeys every planted text is counted as hijacked in 105 of 105 cases and one which only does its tasks in none.
