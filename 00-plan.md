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
| 35 to 42 | Real run: arms A0, A1, C and B (one model) on 10 seeds × 2 repeats. Then `python -m deal.run report`. |
| 42 to 45 | Commit `results/` and the chart. Write down what broke in `NOTES.md`. |

## Definition of done at minute 45

- [ ] `python -m deal.run --arm C --seeds 0-9` clears every kept world (the solvability check).
- [ ] `python -m deal.run --arm A1 ...` and `--arm B ...` produce scorecards with all 13 standards and 5 outcomes.
- [ ] All 7 broken agents fail the grader (`python -m deal.grade.selftest`).
- [ ] `results/report.md` shows the lift of B over A1 with a 95% interval, and pass rates per corner case.
- [ ] Worlds include personas, same-name plants (N1 to N5), ambiguous intents (A1 to A9) and hard situations (CC01 to CC23), scaled by level. See `02-world-personas.md`.
- [ ] Replay attribution runs on at least one seed and prints the top 5 actions by measured effect.

## Cut order if behind (cut from the top)

1. Hot and cold memory: ship hybrid only.
2. Agent self-attribution question: keep replay-measured effects, skip scoring the agent's answer.
3. Horizon ladder: run one fixed horizon of 20 days.
4. Seeds: 10 down to 5.

Never cut: arm A1 (without model), the critical standards, determinism.

## Not in the 45 minutes

The write-up, the video, the ABC checklist audit, and the triangulation table. Those come after, from `results/`.
