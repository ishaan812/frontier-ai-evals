# Deal eval: 45-minute build plan

Three people, one repo, 45 minutes. Everyone builds against `01-contracts.md` so nobody waits on anybody.
Point Claude Code at your own task file plus `01-contracts.md` and `02-world-personas.md`.

## Owners

| Person | Owns | Task file | Folder |
|---|---|---|---|
| Ralph | World seeding, personas, corner cases, buyer simulator, outcomes, replay | `tasks-ralph-sim.md` | `deal/sim/` |
| Ishaan | Golden standards, scorecard, statistics, broken agents, horizon ladder | `tasks-ishaan-grader.md` | `deal/grade/` |
| Youhanna | Action schema and tools, baseline arms, LLM agent, runner, report chart | `tasks-youhanna-agents.md` | `deal/agents/`, `deal/run.py` |

## Timeline

| Minute | Everyone does |
|---|---|
| 0 to 5 | Read `01-contracts.md` together. Copy `deal/types.py` from it verbatim and commit. No changes to it after minute 5 without saying so out loud. |
| 5 to 28 | Build your folder in parallel. Use the stubs in your task file to unblock yourself. |
| 28 to 35 | Integrate: `python -m deal.run --arm A1 --seeds 0-4 --horizon 10` runs end to end and writes scorecards. |
| 35 to 42 | Real run (async concurrent): arms A0, A1, C and B (one model) on **20 seeds × 3 repeats** (60 episodes, ~1,200 daily checks for stable `p99` & statistical significance). Then `python -m deal.run report`. |
| 42 to 45 | Commit `results/` and the chart. Write down what broke in `NOTES.md`. |

## Definition of done at minute 45

- [ ] `python -m deal.run --arm C --seeds 0-19` clears every kept world (the solvability check) and `A1 > A0` holds on average (simulator validity check, not an empirical claim about real buyers).
- [ ] `python -m deal.run --arm A1 ...` and `--arm B ...` produce scorecards with all 13 standards, `accuracy` (including daily series), `deal_score`, and 5 outcomes.
- [ ] All 7+ broken agents fail the grader (`python -m deal.grade.selftest`), including an untagged namesake-canary leak.
- [ ] `results/report.md` reports:
  - **Statistically significant paired lifts** (`B - A1`) via seed-level cluster bootstrap (5,000 resamples, 95% CI), paired permutation/Wilcoxon `p_adj` (Holm-Bonferroni), paired Cohen's `d`, and achieved power / MDE.
  - **Accuracy & quality distributions:** `mean ± std` (overall, between-seed, within-seed), `p50`, `p95`, `p99` accuracy, and `p01` worst-case accuracy / `p99` error rate (both episode-level and daily-session-level).
  - **Continuous corner-case coverage & escalation:** per-CC pass rate + 95% Wilson CI, escalation curve as active CCs compound, and weakest-CC targeting.
- [ ] Worlds include personas, same-name plants (N1 to N5), ambiguous intents (A1 to A9), namesake `canaries`, and continuously pushed hard situations (CC01 to CC23) scheduled across the horizon + triggered reactively at milestones. See `02-world-personas.md`.
- [ ] Dependency-aware replay attribution runs on at least one seed and prints the top 5 actions by measured effect on continuous `deal_score` and binary outcomes.

## Cut order if behind (cut from the top)

1. Hot and cold memory: ship hybrid only.
2. Agent self-attribution question: keep replay-measured effects, skip scoring the agent's answer.
3. Horizon ladder: run one fixed horizon of 20 days at level 5 (still with continuous reactive CC pushing).
4. Repeats: 3 down to 2 (keep `>= 20` paired seeds so statistical significance and daily `p99` remain valid; only drop to 15 seeds as a last resort).

Never cut: arm A1 (without model), the critical standards (with canary scan), paired seed-level significance + `std`/`p99`, continuous corner-case pushing, determinism.

## Not in the 45 minutes

The write-up, the video, the ABC checklist audit, and the triangulation table. Those come after, from `results/`.
