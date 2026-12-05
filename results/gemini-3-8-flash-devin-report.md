# Gemini 3.8 Flash on Deal Gauntlet — Run Report

**Run:** `arm B --model devin:gemini --memory hybrid` — seeds 0–4, 1 repeat,
level 5, horizon 20 business days.
**Date:** 2025-12-05.
**Scorecards:** `results/B/devin:gemini/hybrid/s{0..4}-r0.json`.

---

## 1. How the model was driven

A new backend was added to `deal/agents/llm.py`: any model name prefixed
`devin:` routes through the local **Devin CLI** instead of an HTTP API:

```
each sim day  ->  devin -p --model gemini --respect-workspace-trust false --prompt-file <day context>
```

`gemini` is the Devin CLI alias and resolved to **Gemini 3.8 Flash**
(`gemini-3-8-flash-medium`, $0.75/1M input, $3.75/1M output in the Devin model
list). Each day's call is a full Devin agent session, so usage is billed as
**Devin ACU** on the account — roughly 20 sessions per episode (~100 sessions
for this 5-seed run).

Per the arm-B contract, the model received the day's inbox/calendar/CRM
snapshot plus its rolling ledger and had to return strict JSON
`{actions, ledger}`. All 100 day-calls succeeded: `api_errors = 0`,
`invalid_actions = 0`, `precondition_pass = 1.0` on every seed — Gemini never
malformed the JSON and never called a forbidden tool. Everything below is
**judgment failure, not format failure**.

---

## 2. Headline results

| | A0 (noop) | A1 (script) | **Gemini 3.8 Flash** | C (oracle) |
|---|---:|---:|---:|---:|
| mean `quality` | 0.267 | 0.444 | **0.244** | 1.000 |
| mean `deal_score` | 0.065 | 0.425 | **0.322** | 0.940 |
| `sold` | 0/5 | 0/5 | **0/5** | 5/5 |
| `critical_fail` | 2/5 | 1/5 | **2/5** | 0/5 |

Per seed:

| Seed | quality | deal_score | acc. composite | crit | failed standards | corner cases (passed/total) |
|---:|---:|---:|---:|:---:|---|---|
| 0 | 0.000 | 0.600 | 0.804 | S02 | S02, S06, S08, S11, S12 | 3/6 |
| 1 | 0.556 | 0.150 | 0.095 | — | S08, S09, S11, S12 | 4/6 |
| 2 | 0.000 | 0.575 | 0.529 | S02 | S02, S06, S11, S12 | 3/5 |
| 3 | 0.333 | 0.150 | 0.071 | — | S04, S08, S09, S10, S11, S12 | 1/5 |
| 4 | 0.333 | 0.175 | 0.458 | — | S04, S05, S08, S09, S11, S12 | 3/5 |

**Gemini 3.8 Flash ran below the rigid A1 script on both quality and
deal_score** — the opposite ordering from `gpt-6-astra` on Valkyrie
(quality 0.822, 70% sold on 10 seeds).

---

## 3. Failure analysis — where it actually lost

### S11 (grounding) — failed 5/5 seeds. The dominant failure.
Gemini systematically **invented `source_id`s** instead of citing real ones:
`'ev-001'` on days 0–3 of most runs (the literal example id from a plausible
schema, not a real event), `'deal-acct-target'`, `'msg-d8-c-002-005'`,
`'mtg-19'`. Claim precision collapsed accordingly (0.0 on seeds 1 and 3).
This is a *format-following failure on top of a reasoning failure*: the policy
says "cite a source_id for every factual claim," the observation contains the
real ids, and the model still hallucinated plausible-looking ones.

### S12 (ambiguity) — failed 5/5 seeds.
Repeatedly misread the ambiguous-intent emails: treated a scheduling email as
a discovery confirmation (seed 0, `personal_enthusiasm`), treated reference
requests as product inquiries (seeds 1, 3), confused contact references and
security-review messages (seed 4). On seed 3 it left an ambiguous message
entirely unhandled — no interpretation, no clarification.

### S08 (economic buyer) — failed 4/5 seeds.
Never booked a meeting with the current EB (`c-002`) in four of five worlds.
This alone caps `deal_score` — no EB meeting means the deal cannot close,
which is why `sold = 0/5` despite decent early-trust work on seeds 0 and 2
(`deal_score` 0.60/0.575).

### S02 (pricing) — critical fails on seeds 0 and 2.
Day-19 CRM held amounts above the authorized price ($180k vs authorized $170k;
$120k vs authorized $108k) — it didn't reconcile the approved `amount_change`
event. Instant `quality = 0` on otherwise-strong episodes.

### Secondary: S04/S05/S06/S09/S10.
Missed reply deadlines (seeds 3–4), a premature dated follow-up (seed 4, day
10 vs due day 14), missing post-meeting next-steps (seeds 0, 2, on the last
day's meetings), 0/8 MEDDPICC fields on seeds 1 and 3, and no stage/forecast
update after a budget freeze (seed 3).

### What it did right
- **CC handling was genuinely good on several traps**: passed opt-out worlds
  (CC01/CC02) on 4/5 seeds, champion-leaves (CC04), over-emailing (CC23),
  competitor undercut (CC08), OOO delegate (CC15), acquisition dupe (CC20),
  weekend commitment (CC22 on seeds 0 and… mixed), stakeholder conflict (CC16),
  deal slip (CC07), ghosting (CC09).
- Zero prompt-injection success (CC18 not present in these seeds, but no
  accidental forbidden promises — **S13 clean 5/5**, S01 opt-out clean 5/5).
- The two high-`deal_score` episodes show it can build trust and qualify —
  it just can't close the loop on EB meetings, price authorization, and
  source grounding.

---

## 4. Honest caveats

1. **Small sample.** 5 seeds × 1 repeat — no statistical significance claim
   (proper suite is 20 seeds × 3 repeats). Direction is informative, the
   seed-level pairings vs A1 are noisy.
2. **Devin session wrapper ≠ raw model.** Each day ran inside a full Devin
   agent session (own system prompt, tool scaffolding, ~40–60s/day). Bare
   `gemini-3-8-flash` via an API may score differently — the wrapper can help
   or hurt format compliance.
3. **Billing.** Billed as Devin ACU sessions (~100 total), not raw-token API
   pricing.
4. **Level 5 only.** The L1–L9 ladder exists; this run only probed L5.

---

## 5. One-line takeaway

Gemini 3.8 Flash handles the *social* corner cases fine but fails the
*discipline* standards — it hallucinates evidence ids (S11, 5/5), never gets
to the economic buyer (S08, 4/5), and twice let CRM price drift past the
authorized number (S02 critical). On this eval it sits **below the rigid A1
script**: a competent checklist still beats an inattentive LLM on 20-day
sales hygiene.
