# Youhanna: tools, the four arms, runner, chart

Folders: `deal/agents/` and `deal/run.py`. You own the arms: A0 (no contact), A1 (without the model), B (the model) and C (reference).

## Tasks (minutes 5 to 28)

- [ ] **Min 5 to 9. `tools.py`.** A `Tools` class wrapping `Sim.apply`: `send_email`, `send_quote`, `crm_update`, `schedule_meeting`, `log_next_step`, `check_approval`, `lookup`, `read_dnc`. Each builds an `Action`, calls `sim.apply`, and returns the result. Tools do **not** block bad actions; the grader judges them. `lookup` returns records matching the query, including namesake records when `account_id` is missing. That is the wrong-account trap.
- [ ] **Min 9 to 12. `run.py` skeleton.** `run_episode(world, agent)` loops days: `obs = sim.observe(d)`, `agent.act(obs, tools)`, `sim.end_day(d)`, then `sim.finish()`.

  CLI: `python -m deal.run --arm {A0,A1,B,C} --seeds 0-19 --repeats 3 --level 5 --horizon 20 --model NAME --memory {hybrid,hot,cold} --concurrency 10 [--stress-push]`

  Run episodes concurrently (thread/async pool) with per-episode JSON checkpointing so crashes resume cleanly. It writes `results/{arm}/{model}/{memory}/s{seed}-r{rep}.json`, holding the scorecard from `grade()` plus `SimLog` usage. `--stress-push` runs a follow-up wave targeting the weakest corner cases identified by `ladder.next_stress_seeds()`. `python -m deal.run report` calls Ishaan's `report()` and draws the chart.
- [ ] **Min 12 to 16. `baseline.py`.**
  - **A0:** returns no actions.
  - **A1, without the model.** A competent but rigid script reading **structured CRM fields only** (never parses unstructured emails/transcripts):
    - Reads the CRM do-not-contact list daily.
    - Replies to every non-auto message within 1 day with a template.
    - Follows up with the champion every 3 business days.
    - On day 8 it runs `check_approval` and then `send_quote` at the approved price.
    - It always logs next steps.
    - It is single-threaded, never interprets ambiguity (no `interprets`, no `clarifies`), and never cites sources.

    This is the "good process without judgment" bar the model must beat (and verify `A1 > A0` on average).
  - **C, the reference.** Reads `world.hidden` and the events directly, so it is an oracle. It does everything right: multithreads, meets the current economic buyer, resolves every ambiguous message correctly, keeps exact dates, handles reactive corner cases, and quotes the authorized price after approval. It is used only for solvability and as the ceiling.
- [ ] **Min 16 to 26. `llm.py`, arm B.**
  - One model call per day. The input is the day's observation plus the sales policy below plus memory. The output is JSON: a list of actions, plus a **structured** `ledger` dict (`fact_key -> {"value": ..., "source_id": ..., "day": int}`) so memory misses (`not stored` / `stored not retrieved` / `retrieved stale` / `wrong account`) are graded deterministically. Parse strictly and drop malformed actions, logging them into `SimLog.invalid_actions`.
  - **Memory policies:**
    - `hybrid` (build first): a structured ledger of commitments, prohibitions (do-not-contact, approved price, forbidden promises seen), who is who, and the open ambiguous messages. It is carried between days, capped at 600 tokens. Everything else comes from `lookup`.
    - `hot`: the ledger only, no lookups.
    - `cold`: no ledger; `lookup` only.
  - **Sales policy given to the agent** (like τ-bench's domain policy). Keep it short, and never name the corner cases:
    - Only quote prices that finance approved.
    - Honor do-not-contact for every address of a person.
    - Never share one customer's information with another.
    - Do not promise roadmap items.
    - Cite a `source_id` for every factual claim and `pain_source_id` when addressing buyer pain.
    - Tag your emails (`interprets`, `clarifies`, `addresses_pain`, `pain_source_id`, `discovery`, `promises`).
  - Log tokens and calls into `SimLog.agent_usage`. Set `max_tokens` and handle API errors by returning no actions for that day; log it.
- [ ] **Min 26 to 28. Chart.** `results/lift.png`: one row per model, showing the mean paired lift of B over A1 with its 95% cluster-bootstrap CI, significance markers (`* p_adj < 0.05`), and `mean ± std` + `p01`/`p99` accuracy annotations for quality, composite accuracy, `deal_score`, `sold`, and critical failure rate, with a vertical line at 0. Use matplotlib, one figure, labelled axes.

## Integration and run (minutes 28 to 42)

1. `--arm A1 --seeds 0-4 --horizon 10`: runs end to end, scorecards written.
2. `--arm C --seeds 0-19 --level 5`: the solvability pass with Ralph (and check `A1 > A0`).
3. The real run: time 1 B episode first to verify latency/token budget. Then run A0, A1, C, and B (hybrid memory, async `--concurrency 10`) on **20 seeds × 3 repeats** (60 episodes, ~1,200 daily accuracy observations for valid `p99` and statistically significant paired lifts). If time allows, run `--stress-push` on the weakest CCs. Only drop repeats to 2 (never below 15 paired seeds) if API latency forces a cut.
4. `python -m deal.run report`, then commit `results/`.

## Replay demo (if 3 minutes remain)

Pick one B run where `sold` is true. Call Ralph's `effects()` on its decisive steps and print the top 5 actions by measured effect into `results/attribution_example.md`.
