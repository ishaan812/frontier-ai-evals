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

## Assumptions the arms make about Ralph's sim (check at integration)

- CRM snapshot keys `deal:<account_id>` and `contact:<contact_id>`, each record with a `type` field
  (`crm_records()` in tools.py also infers type from the key prefix).
- Contact records carry `emails: [...]`, `role`, `account_id`, optional `do_not_contact`.
- `read_dnc` returns `{"do_not_contact": [emails], "contact_ids": [...]}` (`dnc_emails()` accepts either).
- `check_approval` returns `{"decided": bool, "approved": bool, "amount": int}`.
- `lookup` returns `{"records": [{"source_id", "account_id", "field", "value", "version", "day"}]}`.
- Event payloads use `from`, `msg_id`, `body`; `opt_out` has `contact_id`; `reorg` has
  `new_economic_buyer_id`; `budget_freeze` has `until_day`; `deal_slip` has `new_close_day`.

## Run

    python -m deal.run --arm A1 --seeds 0-4 --horizon 10
    python -m deal.run --arm C --seeds 0-19 --level 5
    python -m deal.run --arm B --model claude-opus-5-5 --memory hybrid --seeds 0-19 --repeats 3 --concurrency 10
    python -m deal.run report      # summary.json, report.md, lift.png, index.html
    python -m pytest -q tests

## What broke / open

- A0 critically fails S02 on seeds where finance approved a discount: the CRM amount never changes from
  list price. That is what the standard says; worth a sentence in the write-up.
- Arm B has not run against a real model from this session (no API key available here).
