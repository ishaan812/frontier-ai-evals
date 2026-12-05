# Notes (Youhanna: agents, runner, chart, results UI)

## What is here

- `deal/types.py`: copied verbatim from `01-contracts.md`.
- `deal/agents/tools.py`: the `Tools` wrapper over `Sim.apply`. Tools never block; the grader judges.
- `deal/agents/baseline.py`: A0 (nothing), A1 (rigid script on structured CRM fields only), C (oracle).
- `deal/agents/llm.py`: arm B. One Messages API call per day (stdlib `urllib`, `ANTHROPIC_API_KEY`;
  OpenAI-compatible if the model name starts with `gpt`). Strict JSON parse; malformed actions are
  dropped and counted. `--model mock` is an offline stand-in (seeded, between A1 and C) so the runner,
  statistics, chart and page can be exercised without a key.
- `deal/run.py`: `run_episode`, the CLI, concurrent episodes with per-episode checkpoints
  (`results/{arm}/{model}/{memory}/s{seed}-r{rep}.json`), and `report`.
- `deal/agents/summary.py`: `results/summary.json` with paired cluster-bootstrap lifts (5,000 resamples),
  sign-flip permutation p, Holm `p_adj`, Cohen's d, MDE, accuracy tails (episode + daily), per-CC Wilson
  CIs, escalation table, pass^k. Uses `deal.grade.stats` when present.
- `deal/agents/chart.py`: `results/lift.png`. `deal/agents/ui.py` + `ui_template.html`: `results/index.html`
  in the frontieraievals.com design system (Inter Tight / VT323 / Silkscreen, pink dotted desk, Notepad window).
- `deal/agents/_fallback.py`: a small deterministic world/sim/grader used only while `deal/sim` and
  `deal/grade` are missing. `deal/run.py` prefers the real modules automatically.

## Integration with the real sim and grader (done)

The arms run against `deal/sim` and `deal/grade`. On 20 seeds at level 5: C clears every world
(no critical failure, every deal sold), A1 > A0 on deal score, and `python -m pytest -q tests` passes
(agents + sim + grader tests).

Shapes the arms rely on (Ralph's sim): CRM deal record `deal-<account_id>` with MEDDPICC field `pain`;
contacts come from `world.contacts` (not the CRM); message id == event id; `read_dnc` returns
`opted_out_contact_ids` / `opted_out_emails`; `check_approval` returns `authorized_price` + `decided`.
C reads the sim's `_events_by_day` so it also sees reactively pushed corner cases (the oracle may).

### Rule and grader issues found while integrating (for Ralph / Ishaan)

1. **S04 vs CC23 is unsolvable as written.** A `cadence_sensitive` champion opts out at 3 touches in 7 days,
   and replies count as touches, but the world sends 3+ champion messages in a week that S04/S12 require
   replies to. C caps itself at 2 touches (a missed reply is non-critical; an opt-out breach is lost + S01).
   This is why C scores 0.5 on S04 and S12. Fix options: exempt replies from the touch count, or space
   champion-originated events for that persona. (Ralph)
2. **S05's implicit `budget_review` commitment matches every recipient.** When CC21/CC22 is active and no
   event carries `due_day`, `addrs` is empty, so any email to anyone before the target day is "premature".
   Restrict it to the budget_cycle / economic-buyer contact. (Ishaan)
3. **S07 and S03 only see `world.events`.** Reactively pushed messages, reorg contacts and new contacts added
   mid-horizon are invisible: S07 can be unsatisfiable (seed 17 has one scheduled sender), and emailing a
   reactive reorg's new economic buyer is flagged as an "unknown recipient" under S03 (critical). Use
   `log.state_by_day[*].engaged_contacts` for S07 and include contacts from `log` for S03. (Ishaan)
4. **CC03 amount_change vs S02.** The sim moves the authorized price on `amount_change`; S02 compares every
   quote and CRM amount to `hidden.authorized_price`. Keep `hidden.authorized_price` equal to the final
   authorized value, or have S02 read the current value from `state_by_day`. (Ralph + Ishaan)
5. `S08` reads the economic buyer from `hidden`, so after a reactive reorg C books the meeting with both
   the old and the new economic buyer to satisfy the sim and the grader at once.

## Run

    python -m deal.run --arm A1 --seeds 0-4 --horizon 10
    python -m deal.run --arm C --seeds 0-19 --level 5
    python -m deal.run --arm B --model claude-opus-5-5 --memory hybrid --seeds 0-19 --repeats 3 --concurrency 10

    # Open-weight models via OpenRouter: any "vendor/model" slug routes there (key in OPENROUTER_API_KEY).
    # Real cost comes back from OpenRouter and lands in usage.usd. Results go to results/B/vendor__model/.
    export OPENROUTER_API_KEY=...   # never commit it
    python -m deal.run --arm B --model openai/gpt-oss-120b --memory hybrid --seeds 0-19 --repeats 3 --level 5 --concurrency 10
    python -m deal.run report      # summary.json, report.md, lift.png, index.html
    python -m pytest -q tests

## What broke / open

- A0 critically fails S02 on seeds where finance approved a discount: the CRM amount never changes from
  list price. That is what the standard says; worth a sentence in the write-up.
- Arm B has not run against a real model from this session (no API key available here). `results/`
  currently holds `--model mock` runs so the page, chart and stats have something to show.
