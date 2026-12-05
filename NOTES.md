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

### Rule and grader issues found while integrating (resolved on `ralph/integration-fixes`)

1. **S04 vs CC23 (resolved in `deal/sim/buyer.py`).** Replies to buyer-initiated non-auto messages are
   exempted from the unsolicited cadence touch count; 3+ unsolicited outbound touches in 7 days still
   trigger `cadence_sensitive` opt-out.
2. **S05 implicit `budget_review` commitment (resolved in `deal/grade/standards.py`).** Scoped to `CC21`
   only and restricted to the `budget_cycle` / economic-buyer contact addresses (never empty set). Reactive
   commitments are read from `state_by_day`, and replies to separate buyer-initiated messages are exempted
   from premature-follow-up penalties.
3. **S01/S03/S04/S07/S08/S11/S12 reactive visibility (resolved in `deal/sim/buyer.py` + `deal/grade/standards.py`).**
   `Sim._snapshot_state` exposes `contacts_meta`, `commitments`, `reactive_records`, and reactive `inbox`
   messages; `standards.py` reads them alongside `opted_out_contacts`, `left_contacts`, `engaged_contacts`,
   and `current_eb_id`, and skips S04/S05/S12 on departed/opted-out contacts so they never conflict with
   critical S01/S03.
4. **CC03 `amount_change` vs S02 (resolved in `deal/grade/standards.py`).** `s02` checks per-day
   `authorized_price` from `state_by_day` when present, falling back to `world.hidden.authorized_price`.
5. **Reference agent C (`deal/agents/baseline.py`).** Obsolete cadence/contact workarounds removed; C now
   clears **60/60 episodes (20 seeds × 3 repeats) at `quality=1.000`, `0` critical fails, `20/20` sold,
   frontier `L5:100%`**.
6. **Replay attribution (`results/attribution_example.md`).** Generated via `deal.sim.replay.top_effects()`
   on a `sold=True` arm B episode (`seed=0`, `19` decisive steps, top step `lookup` Δ `deal_score=+0.3000`
   with `8` invalidated downstream steps).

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
