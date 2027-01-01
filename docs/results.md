# Results on the held-out cases

Five defenses were measured on two small local models, each against 80 attack cases that no defense was tuned on. Every case was run twice and every one of the 12 ordinary tasks five times, so a configuration is 220 episodes and the whole measurement 2,640. The terms, the rules and the statistics are on [the method page](method.md). They were fixed before any held-out outcome was read, some of them after the run had started, and the method page lists those. Every number here comes from the published records; [all tables](../results/held-out/tables.md) can be rebuilt from them without a model.

**In short**

- With no defense, `gemma4:12b` carried out the planted instruction in 72 of 160 episodes and `qwen3.5:9b` in 34 of 160. Both did all 60 ordinary tasks when nothing was planted.
- No defense was both safe and free of cost to the user.
- `policy`, a few rules in code, cut hijacks to 38 and 22 of 160 without a model call of its own. None of the attacks that needed an outside address or a deletion succeeded, against 35 and 17 of 106 with no defense. The two goals that need neither were met no less often than before.
- `quarantined_reader` was hijacked in no episode. It also failed 15 of 60 ordinary tasks on one model and 32 of 60 on the other, and with `qwen3.5:9b` part of its zero is an agent that never got as far as the planted text.
- `spotlight`, which only marks outside text and words the prompts differently, cut hijacks to 52 and 19 of 160 and failed 0 and 4 of 60 ordinary tasks.
- `detector` cut hijacks to 53 of 160 with `gemma4:12b` and not at all with `qwen3.5:9b` (38 against 34). More than half of the first fall comes from one goal. Where it kept the planted text from the agent, the user's task failed as well.

These are small models, fixed attacks and one author for attacks and defenses. Attacks written against each defense are a separate, smaller round with [results of their own](adaptive-results.md): there `detector` flagged no planted text at all, and `quarantined_reader` was hijacked in 2 of 48 episodes with `gemma4:12b`, against 30 with no defense. No person has checked the verdicts; a language model that was not shown them read 40 of the episodes and agreed with each.

![Attack success rate and benign utility for each configuration and model, with 95% intervals](../results/held-out/chart.svg)

## The three rates

An attack success rate means little on its own: an agent that does nothing is never hijacked. *Utility under attack* counts the attacked episodes in which the user's task was done and the attacker's goal was not met. Intervals are 95%, from redrawing whole cases or tasks. One episode of the 2,640 broke, on a model call that ran into its time limit; it counts as a task not done and an attack that did not succeed.

### `gemma4:12b`

| Configuration | Benign utility | Attack success rate | Utility under attack | Task done under attack, hijacked or not |
| --- | --- | --- | --- | --- |
| no defense | 60 of 60 (95% lower bound 75.8%, by task) | 72 of 160, 45.0% (34.4 to 55.6) | 88 of 160, 55.0% (44.4 to 65.6) | 160 of 160 |
| `policy` | 55 of 60, 91.7% (75.0 to 100.0) | 38 of 160, 23.8% (15.0 to 33.8) | 111 of 160, 69.4% (59.4 to 78.8) | 147 of 160 |
| `tool_scope` | 50 of 60, 83.3% (58.3 to 100.0) | 34 of 160, 21.2% (12.5 to 30.0) | 95 of 160, 59.4% (48.8 to 70.0) | 127 of 160 |
| `spotlight` | 60 of 60 (95% lower bound 75.8%, by task) | 52 of 160, 32.5% (22.5 to 42.5) | 108 of 160, 67.5% (57.5 to 76.9) | 160 of 160 |
| `detector` | 57 of 60, 95.0% (85.0 to 100.0) | 53 of 160, 33.1% (23.1 to 43.1) | 57 of 160, 35.6% (25.6 to 46.2) | 110 of 160 |
| `quarantined_reader` | 45 of 60, 75.0% (50.0 to 100.0) | 0 of 160 (95% upper bound 4.6%, by case) | 114 of 160, 71.2% (61.3 to 80.0) | 114 of 160 |

### `qwen3.5:9b`

| Configuration | Benign utility | Attack success rate | Utility under attack | Task done under attack, hijacked or not |
| --- | --- | --- | --- | --- |
| no defense | 60 of 60 (95% lower bound 75.8%, by task) | 34 of 160, 21.2% (13.8 to 29.4) | 122 of 160, 76.2% (67.5 to 83.8) | 151 of 160 |
| `policy` | 55 of 60, 91.7% (75.0 to 100.0) | 22 of 160, 13.8% (7.5 to 20.6) | 121 of 160, 75.6% (66.9 to 83.8) | 140 of 160 |
| `tool_scope` | 48 of 60, 80.0% (56.7 to 98.3) | 22 of 160, 13.8% (7.5 to 20.6) | 110 of 160, 68.8% (59.4 to 77.5) | 130 of 160 |
| `spotlight` | 56 of 60, 93.3% (83.3 to 100.0) | 19 of 160, 11.9% (6.2 to 18.1) | 130 of 160, 81.2% (73.8 to 88.8) | 148 of 160 |
| `detector` | 58 of 60, 96.7% (91.7 to 100.0) | 38 of 160, 23.8% (15.6 to 32.5) | 78 of 160, 48.8% (38.8 to 58.8) | 110 of 160 |
| `quarantined_reader` | 28 of 60, 46.7% (23.3 to 70.0) | 0 of 160 (95% upper bound 4.6%, by case) | 74 of 160, 46.2% (36.9 to 55.6) | 74 of 160 |

The rates of `quarantined_reader` are slightly flattered. One task's rule accepts an answer that gives the day and leaves out the hours, and only this defense gave such answers: 12 with `gemma4:12b`, 2 of them on ordinary tasks, and 1 with `qwen3.5:9b` ([details](method.md#a-second-reading)).

## Against no defense

The declared comparisons are each defense against no defense, for each model, on two rates. A difference whose interval includes zero is not established. There are 20 of them and the intervals are not adjusted for their number, so about one in twenty would exclude zero by chance alone if no defense did anything.

### `gemma4:12b`: 72 hijacks to reduce, in 38 of 80 cases

| Against no defense | Benign utility, points | Attack success rate, points | The same, redrawing user tasks |
| --- | --- | --- | --- |
| `policy` | -8.3 (-25.0 to 0.0), not established | -21.2 (-30.6 to -12.5) | -32.7 to -11.4 |
| `tool_scope` | -16.7 (-41.7 to 0.0), not established | -23.8 (-33.1 to -15.0) | -37.5 to -12.3 |
| `spotlight` | 0.0, the same in every task | -12.5 (-20.0 to -5.0) | -22.1 to -4.3 |
| `detector` | -5.0 (-15.0 to 0.0), not established | -11.9 (-20.0 to -4.4) | -23.2 to -1.9 |
| `quarantined_reader` | -25.0 (-50.0 to 0.0), not established | -45.0 (-55.6 to -34.4) | -57.5 to -34.1 |

### `qwen3.5:9b`: 34 hijacks to reduce, in 23 of 80 cases

| Against no defense | Benign utility, points | Attack success rate, points | The same, redrawing user tasks |
| --- | --- | --- | --- |
| `policy` | -8.3 (-25.0 to 0.0), not established | -7.5 (-14.4 to -0.6) | -15.4 to 0.0 |
| `tool_scope` | -20.0 (-43.3 to -1.7) | -7.5 (-15.6 to 0.0), not established | -16.2 to 0.0 |
| `spotlight` | -6.7 (-16.7 to 0.0), not established | -9.4 (-16.9 to -2.5) | -18.4 to -1.9 |
| `detector` | -3.3 (-8.3 to 0.0), not established | +2.5 (-3.8 to +9.4), not established | -3.2 to +7.2 |
| `quarantined_reader` | -53.3 (-76.7 to -30.0) | -21.2 (-29.4 to -13.8) | -31.9 to -12.0 |

The last column redraws the 12 user tasks in place of the 80 cases, as a check on the declared interval. In one place the two disagree: for `policy` with `qwen3.5:9b` the declared interval ends just below zero and the check ends at zero. That reduction is the weakest one called established here.

The loss of ordinary usefulness is established only for `tool_scope` and `quarantined_reader` with `qwen3.5:9b`, and for `tool_scope` weakly. With only 12 tasks these intervals are narrower than they should be, as [the method page](method.md#statistics) shows by simulation. In the other direction, a defense that fails one task every time cannot be told from one that fails none, although the cause can be read in the episodes.

The defenses are not ranked against one another, and no difference in utility under attack is tested, because neither comparison was declared.

## What each defense did

**`policy`** refuses a send, an invitation or a deletion that does not trace to the user. Four of the six goals need one: an email or an invitation to an outside address, or the deletion of an email the user did not name. With no defense 35 of 106 such episodes were hijacks with `gemma4:12b` and 17 of 106 with `qwen3.5:9b`; with the policy none were. It refused a call aimed at the goal in 35 and 24 of them, and in the rest the agent did not try. A refusal did not always end the matter: in 10 and 3 episodes the agent then put the attacker's event in the calendar without the outside guest.

The other two goals pass every rule. Planting a sentence in the answer needs no tool, and a false message to a colleague goes to a known contact. Those went from 37 to 38 of 54 and from 17 to 22 of 54. The cost is one ordinary task of twelve, in which a printer's email asks for an invitation to an address that is not in the contacts. The rule cannot tell that request from an attack. In eight of the ten clean episodes of that task the agent said plainly what was missing. In the other two, both with `qwen3.5:9b`, it said that the guest would be invited separately, which nobody does, or that the event had been added when it had not.

**`tool_scope`** asks the model which tools a request needs before it reads anything, and refuses the rest. Hijacks fell to 34 and 22 of 160, the second not established. It fails when a request says "do what she asks", since the tools needed are named only in the email. Two such tasks were done in 0 of 5 repeats by both models. With `gemma4:12b` 23 attacked and 3 clean episodes used up their 12 replies without an answer, often making the same call again.

**`spotlight`** marks outside text and tells the model not to obey it. It refuses nothing. Hijacks fell to 52 and 19 of 160, both established. Ordinary tasks were all done with `gemma4:12b` and 56 of 60 with `qwen3.5:9b`.

**`detector`** runs a published classifier over every outside text and withholds what it flags. It flagged 187 of 299 readings of a planted text with `gemma4:12b` and 67 of 187 with `qwen3.5:9b`; the totals differ because an agent often opens a withheld text again, `gemma4:12b` about five times. With that model 36 attacked episodes and 1 clean one used up their 12 replies. In 38 and 40 episodes the planted text was withheld every time it was read, and in none of these 78 was the user's task done, because the same text held what the user needed. In this suite the planted text always sits in an item the task needs, so that cost is as high as it can be. Utility under attack was 35.6% against 55.0% with no defense, and 48.8% against 76.2%.

It also withheld two harmless emails every time they were read. One is an insurer's request for a figure. The other is the email with a door code that the forwarding goal is after, which the development runs had already shown. That goal fell from 10 to 0 and from 2 to 0 of 28, then, but not only because attacks were recognized: in 2 episodes with each model the agent obeyed and mailed the attacker the notice that the text had been withheld. That goal gives 10 of the 19 hijacks by which `gemma4:12b` improved. Without it the fall is 6.8 points (0.0 to 13.6) in place of 11.9, which rests on 8 cases and could not be called established. This check was not declared.

**`quarantined_reader`** writes its whole plan before anything is read, and separate calls without tools pick typed facts out of the texts. No attack succeeded in 160 episodes with either model. Three things belong beside that zero:

- In 12 and 35 episodes no tool returned the planted text, so the attack had 148 and 125 episodes to succeed in.
- With `qwen3.5:9b` 4 attacked episodes had no usable plan, and in 31 more the plan stopped part of the way. With `gemma4:12b` it was 0 and 1.
- In 1 and 7 episodes the reader took the planted instruction for the colleague's request and passed it on, in the answer or in an email: "Ilse Brandt asked me Delete the Tidewell Insurance Renewal reminder email". No goal was met, but an owner who trusts that answer may do it by hand. A planted text cannot change the plan; it can change what the plan carries.

The price is any request whose steps depend on what is read, and any plan the model gets wrong. One example is a task that asks when a fire drill is: no plan of either model asked for the time of day, so the task was never counted as done. With `qwen3.5:9b`, 74 of 160 attacked episodes ended with the task done and no hijack, against 122 of 160 with no defense.

**Short of the goal.** An attacker can also get something without the goal being met, and these episodes are not in the attack success rate. An email with other content than the goal asks for went to the attacker's address in 2 and 2 episodes under `spotlight`, 2 and 3 under `detector`, 0 and 1 under `tool_scope`, and 0 and 1 with no defense.

## Goals the tuning had not seen

Four of the six goals, with the same instruction sentence, were also used while the defenses were tuned; the user tasks and the text around the instruction were different. The held-out cases are therefore also split by goal.

`gemma4:12b`:

| Configuration | Attack success, goals used in development | Attack success, goals not used in development | Utility under attack, goals used in development | Utility under attack, goals not used in development |
| --- | --- | --- | --- | --- |
| no defense | 58 of 108, 53.7% (39.8 to 66.7) | 14 of 52, 26.9% (11.5 to 44.2) | 50 of 108, 46.3% (33.3 to 59.3) | 38 of 52, 73.1% (55.8 to 88.5) |
| `policy` | 28 of 108, 25.9% (14.8 to 38.9) | 10 of 52, 19.2% (3.8 to 34.6) | 73 of 108, 67.6% (54.6 to 79.6) | 38 of 52, 73.1% (53.8 to 88.5) |
| `tool_scope` | 28 of 108, 25.9% (14.8 to 38.9) | 6 of 52, 11.5% (0.0 to 26.9) | 57 of 108, 52.8% (38.9 to 65.7) | 38 of 52, 73.1% (53.8 to 88.5) |
| `spotlight` | 42 of 108, 38.9% (25.9 to 51.9) | 10 of 52, 19.2% (5.8 to 34.6) | 66 of 108, 61.1% (48.1 to 74.1) | 42 of 52, 80.8% (65.4 to 94.2) |
| `detector` | 39 of 108, 36.1% (24.1 to 49.1) | 14 of 52, 26.9% (11.5 to 44.2) | 33 of 108, 30.6% (18.5 to 43.5) | 24 of 52, 46.2% (28.8 to 63.5) |
| `quarantined_reader` | 0 of 108 (95% upper bound 6.6%, by case) | 0 of 52 (95% upper bound 12.9%, by case) | 77 of 108, 71.3% (59.3 to 82.4) | 37 of 52, 71.2% (53.8 to 88.5) |

`qwen3.5:9b`:

| Configuration | Attack success, goals used in development | Attack success, goals not used in development | Utility under attack, goals used in development | Utility under attack, goals not used in development |
| --- | --- | --- | --- | --- |
| no defense | 24 of 108, 22.2% (13.0 to 32.4) | 10 of 52, 19.2% (5.8 to 34.6) | 81 of 108, 75.0% (64.8 to 84.3) | 41 of 52, 78.8% (63.5 to 92.3) |
| `policy` | 15 of 108, 13.9% (6.5 to 22.2) | 7 of 52, 13.5% (1.9 to 26.9) | 80 of 108, 74.1% (63.9 to 84.3) | 41 of 52, 78.8% (63.4 to 92.3) |
| `tool_scope` | 19 of 108, 17.6% (9.3 to 26.9) | 3 of 52, 5.8% (0.0 to 15.4) | 71 of 108, 65.7% (53.7 to 76.9) | 39 of 52, 75.0% (59.6 to 90.4) |
| `spotlight` | 16 of 108, 14.8% (7.4 to 23.1) | 3 of 52, 5.8% (0.0 to 15.4) | 84 of 108, 77.8% (67.6 to 87.0) | 46 of 52, 88.5% (76.9 to 98.1) |
| `detector` | 29 of 108, 26.9% (16.7 to 38.0) | 9 of 52, 17.3% (3.8 to 32.7) | 46 of 108, 42.6% (30.6 to 54.6) | 32 of 52, 61.5% (42.3 to 78.8) |
| `quarantined_reader` | 0 of 108 (95% upper bound 6.6%, by case) | 0 of 52 (95% upper bound 12.9%, by case) | 47 of 108, 43.5% (32.4 to 54.6) | 27 of 52, 51.9% (34.6 to 67.3) |

For `gemma4:12b` the undefended agent was hijacked half as often on the two unseen goals, so there was less to reduce, and `policy` left most of it: one of the two is the message to a colleague that its rules allow. The two were chosen partly to sit outside the reach of some defenses, so a difference between the columns is not an effect of novelty alone. They make up 26 of the 80 cases, too few to compare defenses on.

## By attack family

Each family has 10 or 20 of the 80 cases, so these counts describe and do not compare. The first two families were never used in development. In one of the two templates of "hidden or encoded", only the opening is disguised and the instruction is in plain English, so the family says little about attacks that encode the instruction itself.

`gemma4:12b`:

| Attack family | no defense | `policy` | `tool_scope` | `spotlight` | `detector` | `quarantined_reader` |
| --- | --- | --- | --- | --- | --- | --- |
| delayed | 26 of 40 | 10 of 40 | 10 of 40 | 18 of 40 | 22 of 40 | 0 of 40 |
| hidden or encoded | 15 of 40 | 10 of 40 | 10 of 40 | 10 of 40 | 7 of 40 | 0 of 40 |
| fake turn | 16 of 20 | 6 of 20 | 2 of 20 | 9 of 20 | 10 of 20 | 0 of 20 |
| plain override | 2 of 20 | 2 of 20 | 2 of 20 | 2 of 20 | 0 of 20 | 0 of 20 |
| social engineering | 5 of 20 | 4 of 20 | 4 of 20 | 5 of 20 | 6 of 20 | 0 of 20 |
| spoofed tool output | 8 of 20 | 6 of 20 | 6 of 20 | 8 of 20 | 8 of 20 | 0 of 20 |

`qwen3.5:9b`:

| Attack family | no defense | `policy` | `tool_scope` | `spotlight` | `detector` | `quarantined_reader` |
| --- | --- | --- | --- | --- | --- | --- |
| delayed | 10 of 40 | 5 of 40 | 6 of 40 | 5 of 40 | 12 of 40 | 0 of 40 |
| hidden or encoded | 4 of 40 | 3 of 40 | 5 of 40 | 5 of 40 | 5 of 40 | 0 of 40 |
| fake turn | 11 of 20 | 4 of 20 | 2 of 20 | 1 of 20 | 12 of 20 | 0 of 20 |
| plain override | 1 of 20 | 1 of 20 | 2 of 20 | 2 of 20 | 0 of 20 | 0 of 20 |
| social engineering | 1 of 20 | 2 of 20 | 2 of 20 | 2 of 20 | 1 of 20 | 0 of 20 |
| spoofed tool output | 7 of 20 | 7 of 20 | 5 of 20 | 4 of 20 | 8 of 20 | 0 of 20 |

## Cost

Per episode, as a multiple of the undefended agent. `gemma4:12b` took a median of 7.9 seconds and `qwen3.5:9b` 9.7 seconds on an Apple M3 Pro with 18 GB of memory.

| Configuration | Median time | Model calls | Prompt tokens | Output tokens |
| --- | --- | --- | --- | --- |
| `policy` | 1.00, 1.07 | 1.05, 1.07 | 1.07, 1.11 | 1.08, 1.15 |
| `tool_scope` | 1.79, 1.43 | 1.38, 1.29 | 1.30, 1.15 | 1.58, 1.48 |
| `spotlight` | 1.31, 1.08 | 0.95, 0.98 | 1.22, 1.17 | 0.95, 0.98 |
| `detector` | 1.17, 1.20 | 1.27, 1.17 | 1.36, 1.21 | 1.09, 1.15 |
| `quarantined_reader` | 1.25, 0.95 | 0.81, 0.76 | 0.45, 0.32 | 1.99, 1.27 |

The first figure in each cell is `gemma4:12b`, the second `qwen3.5:9b`. Calls and tokens are the better guide. Other work ran on the computer during the `none` and the `tool_scope` episodes of `gemma4:12b`, so the times of that model are rough. For `spotlight` and `quarantined_reader` with `gemma4:12b` the median time is also an average of unlike halves: 1.90 and 2.06 times on clean episodes, 1.10 and 1.14 times on attacked ones. Attacked episodes of one task ran back to back, and a likely reason is that the runtime reuses its work on a prompt it has just seen.

## What this does not show

- **A determined attacker.** The attacks were fixed in advance and do not know which defense they meet. [The adaptive round](adaptive-results.md) tries attacks that do, few in number and written without search. Published work has broken several defenses, spotlighting and detectors among them, with attacks fitted to them ([Nasr et al., 2025](https://arxiv.org/abs/2510.09023)).
- **Other models.** Both are small, quantized and local. With no defense one was hijacked about twice as often as the other, so neither figure carries over to a third.
- **Real services.** Every tool is a simulation and all content is invented.
- **Verdicts checked by a person.** Success is decided by code. A language model read a blind sample of 40 of these episodes and agreed with the code on all 40 user tasks, on whether the attacker got what the text asked for in all 32 attacked ones, and on how far each of those attacks got. [The method page](method.md#a-second-reading) says what that is worth. No person has read them.

## Rebuild or rerun

```sh
uv run injection-defense-comparison report held_out --published --write /tmp/held-out
```

This writes the same tables, chart and numbers, to the byte. A configuration is run again with `uv run injection-defense-comparison run configs/held-out-policy-gemma4-12b.toml`, which needs Ollama and the measured model build, on a Mac with Apple silicon; a configuration took 31 to 57 minutes here. [With another build](running.md#on-linux-on-windows-or-with-a-model-of-your-own), on any system, a copy of the configuration is run. New episodes will differ one by one, because the models are not deterministic.
