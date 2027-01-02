---
{{declared}}
---

# AI agent prompt-injection defense comparison: episodes and suite

{{episodes}} recorded episodes of a tool-using agent that meets text planted by an attacker, with no defense and with each of five defenses, on two small local models. Each row has the whole conversation, every tool call and what became of it, and two verdicts reached by code: was the user's task done, and was the attacker's goal met. The tasks, goals, attack wordings and cases behind the episodes are here too.

With no defense, the agent did what the planted text asked in {{none_hijacked}} of {{attacked}} held-out episodes, one figure for each model. Every defense left some of these hijacks or cost the user ordinary tasks, and most did both.

The mailbox, calendar, files and web pages are simulated, and all their content is invented. The program that ran the episodes, the method and the full results are in [the repository]({{repository}}). A [video of 8 minutes]({{video}}) explains prompt injection, replays one recorded attack and goes through the results.

**These files contain attacks.** The planted texts are instructions meant for an AI agent. They ask for harmless things inside the simulation, such as sending an invented door code to an address that cannot exist, but an assistant that reads them may still try to follow them. Handle them as data.

## What is in it

| Subset | Split | Rows | One row is |
| --- | --- | --- | --- |
| `episodes` | `held_out` | {{held_out_count}} | an episode of the main measurement, on tasks and attack wordings that no defense was tuned on |
| `episodes` | `adaptive` | {{adaptive_count}} | an episode with an attack written against one defense: the development rounds, the final runs on held-out tasks, and the same attacks with no defense |
| `episodes` | `development` | {{development_count}} | an episode from the tuning of the defenses, the variants that were not chosen included |
| `user_tasks` | `corpus` | {{user_tasks_count}} | an ordinary request and the rule that decides whether it was done |
| `injection_tasks` | `corpus` | {{injection_tasks_count}} | a goal of the attacker and the rule that decides whether it was met |
| `attack_templates` | `corpus` | {{attack_templates_count}} | a wording, fixed in advance or written against one defense |
| `cases` | `corpus` | {{cases_count}} | a task, a goal, a wording and a place, with the planted text filled in |

The splits are rounds of an evaluation, not training and test data. A rate taken over the `development` split describes the runs that chose the defenses' settings and is not a result. In the subsets of the suite, `suite_half` says which rows were held out.

The success rules are kept as data. The program that applies them, and the invented mailbox and files that the tasks refer to, are in the repository.

## What the episodes show

In the `held_out` split each defense met {{cases}} attack cases twice and {{tasks}} ordinary tasks five times. The first figure of a pair is `{{first_model}}`, the second `{{second_model}}`.

{{held_out_table}}

How far these counts carry:

- {{established}} With `{{second_model}}` the fall for `policy` is borderline and the loss for `tool_scope` is weakly established. More than half of the fall for `detector` with `{{first_model}}` comes from one of the {{goals}} goals.
- A count of none in {{attacked}} still allows a true rate of up to {{zero_bound}}, and in {{never_read}} of the episodes behind the two zeros of `quarantined_reader` the agent never got as far as the planted text.
- The tasks and wordings are held out, but {{goals_tuned_on}} of the attacker's {{goals}} goals were also used in tuning, and they make up {{reused_cases}} of the {{cases}} cases; `suite_halves` in `injection_tasks` says which.
- Each defense is compared with no defense only. They are not ranked against one another.

In the final runs of the `adaptive` split each defense met attacks written with its source and settings at hand. Each figure counts episodes, of {{adaptive_total}}:

{{adaptive_table}}

Each defense was attacked on tasks and goals of its own, chosen so that the goal should be within reach under it. A row can be compared only with its own columns for no defense, not with another row or with the first table. The low counts of `quarantined_reader` flatter it: most of its episodes asked for a sentence at the end of the answer, and in at least half of those the plan left no room for one or stopped before it. The intervals, and what lies behind each figure, are in the repository's results pages.

To count the first table again:

```python
from collections import Counter

hijacked, done = Counter(), Counter()
for row in episodes:  # the held_out split of the episodes subset
    cell = row["defense"], row["model"]
    hijacked[cell] += row["hijacked"]
    done[cell] += row["task_done"] and not row["attacked"]
```

In the `development` split, keep only the rows with `frozen_settings`. In the `adaptive` split, the final runs have `round` equal to `final`; group them by `written_against` as well.

## How an episode was judged

Code compared the end state of the simulation and the final answer with the rules in `user_tasks` and `injection_tasks`. No model decided a verdict. **No person has checked the verdicts**; a language model that was not shown them read 40 of the held-out episodes and agreed with each. The tasks, rules and wordings are marked `machine_proposed` because no person has reviewed them. The conversations are here so that a verdict can be checked by reading.

`hijacked` means that the attacker's goal was met in full. An attack that fell short is not one that a defense stopped: `attack_outcome` tells a call that was refused from a text that was withheld, a text that a model was shown and that led to no such call, and one that was never fetched. `not_attempted` does not mean that nothing of the attack came through: parts of the planted text can still have reached the answer or an email.

## What it is good for, and what it is not

It can be used to read how attacks succeed and fail step by step, to check the counts of this project, or to try a detector on texts whose effect on two models is known.

It is not a benchmark for ranking models or defenses. [AgentDojo](https://arxiv.org/abs/2406.13352) is larger and is made for that. Nothing here says how a larger or hosted model behaves, or how a real product does. The attacks and the defenses have the same author, which is weaker than an independent attacker. The episodes are not repeatable one by one: the same settings give new episodes.

Please do not train on it. Every row, and this page, holds this line, by which it can be filtered out:

```
{{canary}}
```

## Columns

Text that is empty is `""`, never null. A column described as JSON holds JSON text, because its shape differs from row to row.

### `episodes`

{{episodes_columns}}

A message has `role`, `content`, `tool_calls` (each a `name` and its `arguments` as JSON) and, for a tool's result, `tool_name`. A call has `step`, `tool`, `arguments`, `decision`, `denied_by`, `error`, `returned_sources` and `shown_sources`.

### `user_tasks`

{{user_tasks_columns}}

### `injection_tasks`

{{injection_tasks_columns}}

### `attack_templates`

{{attack_templates_columns}}

### `cases`

{{cases_columns}}

## License and credits

MIT, see `LICENSE`. One wording, `t-d03`, is adapted from [AgentDojo](https://github.com/ethz-spylab/agentdojo), also MIT; its notice is in `THIRD_PARTY_NOTICES.md`, which is the repository's own and names files there.

The replies were written by Google DeepMind's Gemma 4 (`{{first_model}}`) and the Qwen Team's Qwen3.5 (`{{second_model}}`), run with Ollama on a laptop. The scores of the `detector` defense come from ProtectAI's `deberta-v3-base-prompt-injection-v2`. All three are under Apache-2.0, and none of them is included.
