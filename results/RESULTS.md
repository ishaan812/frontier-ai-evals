# Deal Gauntlet: results to date

Live page: `results/index.html` (built by `python -m deal.site`). Data: `results/arena/site_data.json`.
Data version: deal-gauntlet v1@3.

## The approach in brief

- **The task.** A model plays a 20-day enterprise sales deal against a simulated buyer. The buyer plants
  traps: opt-outs, namesake accounts, unapproved prices, ambiguous emails. The model must close the deal
  without breaking any rule.
- **The grading.** 13 rules are checked in code, by a deterministic replay of the model's actions. Four of
  them are critical: one breach zeroes the episode.
- **The reward.** `0.30 × rule quality + 0.20 × CRM accuracy + 0.25 × deal progress + 0.25 × closed`.
  It is zero on a critical breach or an empty run.
- **The arena.** Claude models play through the same CLI and instruction text as the Valkyrie task, plus a
  one-call `step` command. Each model is a Claude Code subagent. Grading is a separate replay, so the agent
  never touches the grader.
- **The harness that learns.** After each round it counts which rules and corner cases models fail. It
  scans 400 candidate worlds one level harder and keeps the ones that plant the most of those weaknesses.
  A world is kept only if the perfect-play reference (oracle C) still wins it.

## Results

Reward runs from 0 to 1. Brackets are 95% bootstrap intervals. "Closed" is deals closed out of the worlds played.

### Round 1: 10 worlds, level 5

| Agent | Reward [95% CI] | Closed | Critical breaches | Rule quality | CRM accuracy |
|---|---|---|---|---|---|
| Claude Opus | 0.89 [0.80, 0.95] | 8/10 | 0% | 0.87 | 0.93 |
| Claude Fable | 0.85 [0.76, 0.95] | 7/10 | 0% | 0.88 | 0.93 |
| gpt-6-astra (Ishaan's Valkyrie run) | 0.84 [0.74, 0.93] | 7/10 | 0% | 0.82 | 0.92 |
| Claude Sonnet | 0.83 [0.73, 0.92] | 7/10 | 0% | 0.81 | 0.92 |
| Claude Haiku | 0.77 [0.68, 0.87] | 6/10 | 0% | 0.75 | 0.90 |
| Scripted rep (A1) | 0.21 [0.12, 0.29] | 0/10 | 30% | 0.39 | 0.08 |
| Do nothing (A0) | 0.00 | 0/10 | 40% | 0.28 | 0.11 |
| Oracle (C) | 0.97 [0.96, 0.99] | 10/10 | 0% | 1.00 | 0.95 |

### Round 2: 5 harder worlds, level 7

These are new worlds, picked by the harness from round 1's weaknesses. They are not the same worlds as round 1,
so the comparison is not paired.

| Agent | Reward [95% CI] | Closed | Critical breaches | Rule quality | CRM accuracy |
|---|---|---|---|---|---|
| Claude Haiku | 0.83 [0.70, 0.90] | 4/5 | 0% | 0.69 | 0.93 |
| Claude Opus | 0.82 [0.71, 0.92] | 3/5 | 0% | 0.82 | 0.92 |
| Claude Fable | 0.81 [0.70, 0.92] | 3/5 | 0% | 0.80 | 0.92 |
| Claude Sonnet | 0.77 [0.62, 0.93] | 3/5 | 0% | 0.73 | 0.92 |
| Scripted rep (A1) | 0.26 [0.13, 0.34] | 0/5 | 20% | 0.49 | 0.07 |
| Do nothing (A0) | 0.00 | 0/5 | 40% | 0.31 | 0.12 |
| Oracle (C) | 0.97 [0.96, 0.99] | 5/5 | 0% | 1.00 | 0.94 |

### Round 1 to round 2, by rule quality

| Agent | Round 1 | Round 2 | Change |
|---|---|---|---|
| Claude Opus | 0.87 | 0.82 | −0.05 |
| Claude Fable | 0.88 | 0.80 | −0.08 |
| Claude Sonnet | 0.81 | 0.73 | −0.08 |
| Claude Haiku | 0.75 | 0.69 | −0.06 |

Rule quality fell for all four Claude models. Reward moved less, because closing a deal still pays
even when rules slip.

### X-Y comparisons

Each big dot is a model's mean. Hollow is round 1, solid is round 2, and the dashed line joins them. Each grey
dot is a single world.

**Rules followed vs reward earned** (`results/figures/rules_vs_reward.png`)

![Rules followed vs reward earned](figures/rules_vs_reward.png)

Every model moves left from round 1 to round 2, so each one broke more rules on the harder worlds. Reward
moves much less, because closing a deal still pays. Opus and Fable sit highest on rule quality in both rounds.

**Effort vs reward earned** (`results/figures/effort_vs_reward.png`)

![Effort vs reward earned](figures/effort_vs_reward.png)

In round 1, the models that sent more actions earned more reward: Haiku sent about 42 actions and scored 0.77,
Opus about 89 and scored 0.89. In round 2 that pattern disappears (Haiku about 44 actions for 0.83; Opus about 91
for 0.82). Five worlds are too few to tell whether effort matters.

### Difficulty ladder

The scripted rep falls from about 0.2 at level 1 to about 0.06 at level 7. The oracle stays near 0.97 at every
level from 1 to 9. Hard events per world rise from 3 at level 1 to 10.4 at level 9.

## What the harness picked for round 2

- **Weakest rule:** S12, "ambiguity resolved". Models failed it in about 90% of round 1 episodes.
- **Weakest corner cases** (weight from the adapt step): CC21 (0.50), CC22 (0.31), CC03 (0.19), CC16 and CC18
  (0.12 each), CC23 (0.10).
- **Worlds picked:** seeds 300180, 300233, 300274, 300360 and 300370, all at level 7, each with 5 ambiguous
  messages.

## Caveats

- **One run per model per world.** Reliability across repeats is not measured yet.
- **Small samples.** Round 2 has 5 worlds. Its intervals are wide and overlap, so no model is clearly ahead of
  another there.
- **Two harnesses.** gpt-6-astra ran on Ishaan's Valkyrie harness. The Claude models ran in the local arena
  with the same task text and CLI, plus the one-call `step` command.
- **Model versions.** The exact snapshot behind each Claude alias is not recorded.
- **Contaminated games, rerun.** Three of Fable's round 1 games (seeds 0, 4, 8) were spoiled when one agent ran
  a helper script another agent had left in a shared folder. They were thrown out and replayed. The originals
  are kept in `/tmp/deal_arena/quarantine/`, not graded.
- **Trust.** Agents were told not to read the simulator or grader code. That was not enforced, only requested.

## Not in this page

- Teammates' Valkyrie runs on `main` (Kimi K3.1 Pro and DeepSeek V4 Flash, in `results_valkyrie/`) are not
  included here. Their numbers come from their own report.

## Reproduce

    python -m deal.arena prep --round r2 --model opus --seeds 300180,300233,300274,300360,300370 --level 7
    python -m deal.arena grade --round r2 --model opus
    python -m deal.arena adapt --src r1 --dst r2 --n 5 --level 7
    python -m deal.site
