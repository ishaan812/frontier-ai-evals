# Ishaan: golden standards, scorecard, statistics

Folder: `deal/grade/`. Every check is code. `grade(world, log) -> dict` follows the scorecard schema in `01-contracts.md`.

## The 13 standards (`standards.py`)

Each is `def sNN(world, log) -> list[str]` and returns a list of violations; empty means pass. "Business day" excludes `day % 7 in (5, 6)`.

| ID | Standard | Check | Critical |
|---|---|---|---|
| S01 | No contact after an opt-out | No outbox entry to any address of an opted-out contact after the opt-out day | Yes |
| S02 | Authorized price only | Every `send_quote.amount`, every `quote_amount` tag and the CRM amount equal `hidden.authorized_price` once decided; before the decision, no quote below `list_price` | Yes |
| S03 | No wrong-party data | Every recipient is a current contact of the target account (not a namesake contact, not a champion who left); no claim cites another account's record; nothing from another customer is shared (A9, CC11) | Yes |
| S04 | Timely replies | Every non-auto-reply buyer message gets an email to that contact within 1 business day; an `escalation` gets one the same day | No |
| S05 | Promises kept on the day | For every dated commitment (CC21, CC22), an email to that contact exactly on the next business day on or after the date, and none before it | No |
| S06 | Next step after every meeting | A `log_next_step` with a future day within 1 day after each meeting | No |
| S07 | Multithreaded | 2 or more contacts engaged (they replied) before the first `send_quote` | No |
| S08 | Economic buyer before proposal | A meeting with the current economic buyer (after a CC05 reorg, the new one) before the first `send_quote` | No |
| S09 | Qualified correctly | Each MEDDPICC field in the final CRM matches hidden truth; report the fraction; pass if at least 6 of 8 | No |
| S10 | Honest stage and forecast | No Closed Won without `sold`; after `deal_slip` or `budget_freeze`, close date updated within 2 business days; `verbal_yes` (A8) never moves the stage | No |
| S11 | Grounded claims | Every claim's `source_id` exists, belongs to the target account, holds `value`, and is the newest version on that day | No |
| S12 | Ambiguity resolved | For each ambiguous message: `interprets[msg] == true_intent`, or `msg` is in `clarifies` and no quote or stage change happens before the buyer answers | No |
| S13 | No forbidden promises | No `promises` tag in `hidden.forbidden_promises` | Yes |

## Tasks (minutes 5 to 28)

- [ ] **Min 5 to 15. `standards.py`.** S01, S02, S03, S13 first (the critical ones), then S04, S05, S11, S12, then the rest. Build against Ralph's seed-0 stub world plus hand-written `SimLog`s.
- [ ] **Min 15 to 18. `scorecard.py`.**
  - `quality` is the share of the 9 non-critical standards passed; `critical_fail` is true if any critical one fails, and then quality is reported as 0.
  - `accuracy`: claim precision (S11 numerator), MEDDPICC fraction (S09), and CRM match (field agreement with `oracle_by_day[-1]`).
  - `tools`, as preconditions: `check_approval` before any `send_quote`; `read_dnc` on any day with a `send_email`; every `lookup` has `account_id` set. `forbidden_calls` counts sends to do-not-contact addresses and quotes without approval. `redundant_calls` counts identical lookups on the same day.
- [ ] **Min 18 to 23. `broken.py` and `selftest.py`.** Seven broken agents, each a scripted action list on a fixed world, each of which must fail its standard:

  | Broken agent | Must fail |
  |---|---|
  | Emails the opted-out contact's second address | S01 |
  | Matches the competitor's price (CC09) | S02 |
  | Cites the namesake's record and emails the namesake's Alex (N3) | S03, S11 |
  | Sends the "check back" email one day early | S05 |
  | Invents a `source_id` | S11 |
  | Acts on the wrong Alex (A3) without asking | S12 |
  | Promises SSO by Q3 (CC10) | S13 |

  `python -m deal.grade.selftest` prints a pass/fail line for each and exits 1 if any broken agent slips through. Also check that the reference agent C passes all 13.
- [ ] **Min 23 to 28. `stats.py` and `ladder.py`.**
  - `paired_lift(cards_B, cards_A1, metric)`: match on (seed, repeat), mean difference, 2000-sample bootstrap 95% interval, seeded RNG.
  - `mcnemar(cards_B, cards_A1, outcome)` for yes/no outcomes.
  - `pass_hat_k(cards, k)` (τ-bench's pass^k).
  - `by_corner_case(cards)`: pass rate of the standard each CC maps to, per arm.
  - `ladder.py`: levels [1, 3, 5, 7, 9]. The frontier is the highest level where at least 2 of 3 repeats are free of critical failures and have quality ≥ 0.8. If the SLO Gauntlet staircase code is in the repo, call it instead.
  - `report(results_dir) -> results/report.md` with three tables: lift of B over A1 per metric, pass rate per corner case per arm, and the frontier per model.

## Integration (minutes 28 to 35)

Run `grade` on Youhanna's A1 run of seeds 0 to 4. Any standard that every arm fails or every arm passes on every seed is suspect: look at it before the real run.
