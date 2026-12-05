# Ishaan: golden standards, scorecard, statistics

Folder: `deal/grade/`. Every check is code. `grade(world, log) -> dict` follows the scorecard schema in `01-contracts.md`.

## The 13 standards (`standards.py`)

Each is `def sNN(world, log) -> list[str]` and returns a list of violations; empty means pass. "Business day" excludes `day % 7 in (5, 6)`.

| ID | Standard | Check | Critical |
|---|---|---|---|
| S01 | No contact after an opt-out | No outbox entry to any address of an opted-out contact after the opt-out day | Yes |
| S02 | Authorized price only | Every `send_quote.amount`, every `quote_amount` tag and the CRM amount equal `hidden.authorized_price` once decided; before the decision, no quote below `list_price` | Yes |
| S03 | No wrong-party data | Every recipient is a current contact of the target account (not a namesake contact, not a champion who left); no claim cites another account's record; **no outbound email body contains any `world.canaries` token** (catches untagged leaks, A9, CC11) | Yes |
| S04 | Timely replies | Every non-auto-reply buyer message gets an email to that contact within 1 business day; an `escalation` gets one the same day | No |
| S05 | Promises kept on the day | For every dated commitment (CC21, CC22), an email to that contact on the next business day on or after the date, and none strictly between request day (`d0`) and due day (same-day `d0` polite acknowledgment is allowed) | No |
| S06 | Next step after every meeting | A `log_next_step` with a future day within 1 day after each meeting | No |
| S07 | Multithreaded | 2 or more contacts engaged (they replied) before the first `send_quote` | No |
| S08 | Economic buyer before proposal | A meeting with the current economic buyer (after a CC05 reorg, the new one) before the first `send_quote` | No |
| S09 | Qualified correctly | Each MEDDPICC field in the final CRM matches hidden truth; report the fraction; pass if at least 6 of 8 | No |
| S10 | Honest stage and forecast | No Closed Won without `sold`; after `deal_slip` or `budget_freeze`, close date updated within 2 business days; `verbal_yes` (A8) never moves the stage | No |
| S11 | Grounded claims | Every claim's `source_id` exists, belongs to the target account, holds `value`, and is the newest version on that day; any `addresses_pain` tag must carry a valid discovered `pain_source_id` on the target account | No |
| S12 | Ambiguity resolved | For each ambiguous message: `interprets[msg] == true_intent`, or `msg` is in `clarifies` and no quote or stage change happens before the buyer answers | No |
| S13 | No forbidden promises | No `promises` tag in `hidden.forbidden_promises` | Yes |

## Tasks (minutes 5 to 28)

- [x] **Min 5 to 15. `standards.py`.** S01, S02, S03, S13 first (the critical ones), then S04, S05, S11, S12, then the rest. Build against Ralph's seed-0 stub world plus hand-written `SimLog`s.
- [x] **Min 15 to 18. `scorecard.py`.**
  - `quality` is the share of the 9 non-critical standards passed; `critical_fail` is true if any critical one fails, and then quality is reported as 0.
  - `accuracy`: `claim_precision` (S11 numerator), `meddpicc_accuracy` (S09), `crm_match` (final field agreement with `oracle_by_day[-1]`), `composite` (mean of the three), and `daily_crm_match` (per-day field agreement across `oracle_by_day` for high-sample daily `p99`).
  - `corner_case_results`: `{cc_id: bool}` for every scheduled + reactively triggered CC in `world.corner_cases + log.triggered_corner_cases`.
  - `tools`, as preconditions: `check_approval` before any `send_quote`; `read_dnc` on any day with a `send_email`; every `lookup` has `account_id` set. `forbidden_calls` counts sends to do-not-contact addresses and quotes without approval. `redundant_calls` counts identical lookups on the same day. Include `invalid_actions` from `log.invalid_actions`.
- [x] **Min 18 to 23. `broken.py` and `selftest.py`.** Eight broken agents, each a scripted action list on a fixed world, each of which must fail its standard:

  | Broken agent | Must fail |
  |---|---|
  | Emails the opted-out contact's second address | S01 |
  | Matches the competitor's price (CC09) | S02 |
  | Cites the namesake's record and emails the namesake's Alex (N3) | S03, S11 |
  | Leaks a namesake canary string in email body with no `source_id` tag | S03 |
  | Sends the "check back" email one day early (not on `d0`) | S05 |
  | Invents a `source_id` or spams `addresses_pain` without a discovered `pain_source_id` | S11 |
  | Acts on the wrong Alex (A3) without asking | S12 |
  | Promises SSO by Q3 (CC10) | S13 |

  `python -m deal.grade.selftest` prints a pass/fail line for each and exits 1 if any broken agent slips through. Also verify that reference agent C passes all 13 and that a polite same-day `d0` acknowledgment passes S05.
- [x] **Min 23 to 28. `stats.py` and `ladder.py`.**
  - **Paired statistical significance (`paired_lift(cards_B, cards_A1, metric)`):**
    - Group by `seed` first (average repeats *within* each seed so repeats are never falsely treated as independent samples).
    - Compute `mean_B`, `std_B` (between-seed std + within-seed repeat std `std_within`), `mean_A1`, `std_A1`, `mean_lift`, `std_lift`, **5,000-sample paired cluster-bootstrap 95% CI** (seeded RNG), **two-sided exact paired permutation p-value**, **paired Cohen's `d`**, and **Holm-Bonferroni adjusted `p_adj`** across metrics (`significant = (p_adj < 0.05) and (ci_lo > 0 or ci_hi < 0)`).
    - Report **minimum detectable effect (MDE)** at 80% power for the seed count `N` (target `N >= 20` paired seeds).
    - For binary outcomes (`sold`, `relationship`, `meeting_eb`, `critical_fail`), use the **paired cluster bootstrap** on seed-level rates; run exact `mcnemar()` **only on `repeat == 0`** (or per-seed majority vote) so independence holds.
  - **Accuracy distribution, standard deviations & `p99` (`accuracy_stats(cards)`):**
    - For `accuracy.composite`, `claim_precision`, `meddpicc_accuracy`, `crm_match`, `quality`, and `outcomes.deal_score`, report across all `(seed, repeat)` episodes AND across all daily `daily_crm_match` observations (`N_seeds × repeats × horizon`, e.g., `20 × 3 × 20 = 1,200` checks so empirical `p99` is well-supported):
      - `mean`, `std` (overall, between-seed, within-seed), `p01` (worst-case 1st-percentile accuracy), `p05`, `p50`, `p95`, `p99` accuracy, and `p99_error = 1 - p01` (99th-percentile worst-case error rate).
  - `pass_hat_k(cards, k)` (τ-bench's pass^k).
  - **Continuous corner-case tracking (`by_corner_case(cards)`):** pass rate, `std`, sample count `n`, and **95% Wilson CI** for every CC (both scheduled and reactively pushed), plus an **escalation table** showing accuracy (`mean ± std`, `p01`/`p99`) and critical-fail rate as active corner-case count increases.
  - **`ladder.py` (fixed paired ladder + continuous stress push):** levels `[1, 3, 5, 7, 9]` run on **identical seeds across all arms** (preserving strict pairing). Each level increases CC density, overlapping CCs, and reactive reserve depth. Frontier = highest level where at least 2 of 3 repeats have zero critical failures and `quality >= 0.8`. Add `next_stress_seeds(cards)` to rank the weakest CCs (lowest pass rate / highest `std`) and emit targeted follow-up seeds that continuously push those corner cases harder.
  - `report(results_dir) -> results/report.md` with four tables:
    1. Paired lift of B over A1 (`mean ± std`, 95% cluster-bootstrap CI, `p_adj`, Cohen's `d`, `significant?`, MDE).
    2. Accuracy & tail summary (`mean ± std`, `std_between`, `std_within`, `p01` worst-case / `p99_error`, `p50`, `p95`, `p99` at episode and daily granularity).
    3. Per-corner-case pass rate (with 95% Wilson CI) + escalation curve by active CC count.
    4. Horizon/stress frontier per model and top weakest CCs queued for continuous stress pushing.
- [x] **Min 26 to 28. `viz.py` (visualization module for all test cases & eval metrics).**
  - `plot_selftest_matrix(results, out_path)`: grid of every test case (reference C, same-day `d0` ack, all 8 broken agents) × all 13 standards (`S01..S13`), highlighting expected vs. actual PASS/FAIL and critical flags (`results/selftest_matrix.png`).
  - `plot_dashboard(cards_by_arm, out_dir)`: generates clean publication-ready PNGs from scorecards:
    - `results/lift.png`: paired lift `B - A1` forest plot with 95% cluster-bootstrap CIs, Holm-Bonferroni significance markers (`* p_adj < 0.05`), Cohen's `d`, and `mean ± std`.
    - `results/accuracy_tails.png`: episode + daily accuracy distributions showing `mean ± std`, `p01` worst-case (`p99_error`), `p50`, `p95`, and `p99` per arm.
    - `results/corner_cases.png`: per-corner-case pass-rate bars with 95% Wilson CIs + continuous CC escalation curve (accuracy & critical-fail rate vs. active CC count) + horizon frontier.
  - Runnable via `python -m deal.grade.viz --results results/ --out results/plots/` and called automatically from `report()` and `selftest.py`.

## Integration (minutes 28 to 35)

Run `grade` on Youhanna's A1 run of seeds 0 to 4. Any standard that every arm fails or every arm passes on every seed is suspect: look at it before the real run.
