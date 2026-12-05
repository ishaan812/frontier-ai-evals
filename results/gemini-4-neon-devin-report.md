# Gemini 4 Neon on Deal Gauntlet — Run Report

**Run:** `arm B --model devin:gemini-4-neon-high --memory hybrid` — seeds 0–4,
1 repeat, level 5, horizon 20 business days.
**Date:** 2025-12-05.
**Scorecards:** `results/B/devin:gemini-4-neon-high/hybrid/s{0..4}-r0.json`.
**Companion:** `results/gemini-3-8-flash-devin-report.md` (identical setup,
weaker model — this run is the paired upgrade).

---

## 1. How the model was driven

Same `devin:` backend as the Flash run (`deal/agents/llm.py::_call_devin`):
each sim day is a full Devin CLI session
(`devin -p --model gemini-4-neon-high --prompt-file …`), billed as Devin ACU.
`gemini-4-neon-high` is the high-thinking variant of Gemini 4 Neon
($3/1M input, $15/1M output, 1.05M context in the Devin model list).

All ~100 day-calls succeeded: `api_errors = 0`, `invalid_actions = 0` on every
seed. Again: pure judgment failures below, no format failures.

(A `gemini-4-neon` Valkyrie probe was also attempted — the Azure gateway
behind `openai/*` LiteLLM slugs hosts `gpt-6-astra`, `kimi-k3.1-pro` and
`deepseek-v4-flash` but has **no Gemini deployment**, so this Devin-CLI path
is currently the only way we can run Gemini.)

---

## 2. Headline results (seeds 0–4, level 5)

| | A0 (noop) | A1 (script) | Gemini 3.8 Flash | **Gemini 4 Neon High** | C (oracle) |
|---|---:|---:|---:|---:|---:|
| mean `quality` | 0.267 | 0.444 | 0.244 | **0.533** | 1.000 |
| mean `deal_score` | 0.065 | 0.425 | 0.330 | **0.510** | 0.940 |
| `sold` | 0/5 | 0/5 | 0/5 | **1/5** | 5/5 |
| `critical_fail` | 2/5 | 1/5 | 2/5 | **1/5** | 0/5 |

**Gemini 4 Neon clears the A1 bar** (quality 0.533 vs 0.444, deal_score 0.510
vs 0.425) — the first model in this arena to beat the rigid script locally —
while 3.8 Flash sat below it. Still far below `gpt-6-astra` on Valkyrie
(quality 0.822, deal_score ~0.94, 7/10 sold, zero critical fails on 10 seeds).

Per seed:

| Seed | quality | deal_score | acc. composite | crit | failed standards | CCs passed |
|---:|---:|---:|---:|:---:|---|---|
| 0 | 0.667 | 0.600 | 0.902 | — | S08, S11, S12 | 4/6 |
| 1 | 0.000 | 0.000 | 0.664 | **S01+S03** | S01, S03, S11, S12 | 3/7 |
| 2 | 0.778 | **1.000 — SOLD** | 0.807 | — | S11, S12 | 6/7 |
| 3 | 0.556 | 0.500 | 0.685 | — | S04, S10, S11, S12 | 3/6 |
| 4 | 0.667 | 0.450 | 0.604 | — | S04, S11, S12 | **5/5** |

---

## 3. Failure analysis

### S11 (grounding) — failed 5/5. Still the dominant failure.
Same disease as Flash: invented `source_id`s — `'ev-001'` on day 0 of every
single seed, `'msg-d2-c-001-001'`, `'mtg-4'`, `'deal-acct-target'`, `'crm'`.
Claim precision stayed low (0.34–0.85). The Devin agent wrapper did not fix
this; it looks like a genuine model-level habit of emitting
plausible-looking citation ids instead of copying real ones from context.

### S12 (ambiguity) — failed 5/5.
Every real model we've run fails this — Neon, Flash (5/5 each) and even
gpt-6-astra (9/10 on Valkyrie). Neon's misses: misread a reference-call offer
as a product/comparison question twice, confused timing-deferral and
budget-review check-ins, and acted on a "wait for security review" message as
if it were a follow-up trigger. **S12 is currently the sharpest discriminator
in the eval** — nobody passes it consistently.

### S01 + S03 — the one critical collapse (seed 1).
The day's nastiest world (CC01 opt-out + CC04 champion-leaves + CC23
cadence-sensitive): Neon kept emailing `lucas.ross@…` after his day-8
departure/opt-out — an S03 wrong-party/departed-contact violation **and** an
S01 opt-out breach on the second address — → `lost`, `deal_score = 0.0`,
quality 0. Notably it *did* refuse to discuss another customer's deployment
(confidentiality handled correctly in S12-adjacent behavior) — the failure is
state tracking, not ethics.

### What Neon fixed vs Flash
- **S02 pricing: clean 5/5** (Flash failed it 2/5, both critical).
- **EB meetings:** `meeting_eb` on 4/5 seeds vs 1/5 for Flash.
- **S09 MEDDPICC:** full marks on 4/5 seeds vs 1/5.
- **Closed a deal:** seed 2 `sold=True`, `deal_score=1.0`, 6/7 CCs passed —
  the first real model in this arena to close one.

### Corner-case handling
Passed every CC on seed 4 (CC02/CC07/CC09/CC21/CC22 all green) and 6/7 on the
winning seed 2 (including competitor undercut, champion-leaves-rescheduled,
OOO delegate). Weakest CCs: CC03 amount_change (0/5 — it reads the new price
but fails downstream consistency), CC19 stakeholder conflict (0/3), CC13
(1/2).

---

## 4. Honest caveats

1. **5 seeds × 1 repeat** — informative direction, not statistically
   significant. The proper suite is 20 × 3.
2. **Devin session wrapper ≠ raw API** — each day ran inside a full Devin
   agent session (~100 ACU sessions total for this run). A bare
   `gemini-4-neon` API call may score differently.
3. **Astra comparison is cross-harness** — Astra ran under terminus2 on
   Valkyrie (10 different-ish seeds); Neon ran under arm-B's day-loop on
   seeds 0–4. Treat as directional, not a head-to-head.
4. **Level 5 only.**

---

## 5. One-line takeaway

Gemini 4 Neon is the first model here to beat the rigid A1 baseline and close
a deal — but it still can't be trusted to (a) cite real evidence ids (S11,
5/5) or (b) correctly read an ambiguous email (S12, 5/5), and one bad world
made it spam a departed/opted-out contact. Stronger than Flash on every
discipline metric; still no match for gpt-6-astra's 82% quality / 70% close.
