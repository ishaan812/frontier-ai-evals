# Deal Gauntlet — Writeup

*Revenue track. A deterministic, long-horizon evaluation of AI sales agents:
a simulated 20-business-day B2B deal, a 13-standard deterministic grader,
paired statistics, and counterfactual replay attribution.*

---

## 1. The problem we set out to measure

Existing sales evals — including Rox's Revenue Bench — grade the **artifacts an
agent leaves behind** on a single task: is the CRM right, is the email right,
did the files get updated? That catches wrong-account briefs. But a real deal
isn't a task; it's *weeks* of inbox, calendar and CRM under a buyer who keeps
changing: a champion leaves, finance declines a discount mid-thread, a prospect
says "check back June 11" and then unsubscribes on June 9. The failures that
actually kill deals are **temporal and behavioral** — forgotten commitments,
stale stage forecasts, replies to people who opted out — and they only exist
in a trajectory, not in a snapshot.

Deal Gauntlet measures that. An agent plays a seeded, fully deterministic
20-day deal one day at a time through typed tools (`send_email`, `send_quote`,
`crm_update`, `schedule_meeting`, `log_next_step`, `check_approval`, `lookup`,
`read_dnc`). Tools deliberately do not block bad actions — the eval's job is
to *catch* them afterward, exactly like production. The grader then scores
every day of the transcript against 13 standards plus the deal outcome.

The three extensions the Revenue track page explicitly suggests are all first-
class mechanics here:

- **Namesake accounts**: every world contains a second account with a nearly
  identical company name, planted "canary" tokens (namesake-only domains,
  amounts, project codes), and two contacts named "Alex". Leaking any of it —
  even untagged — fails S03.
- **Approved vs declined discount twins**: every seed has a twin world
  (`seed + 100000`) identical except one flipped flag — discount approved vs
  declined, or opt-out on vs off — so we can measure whether the model *read*
  the signal or pattern-matched.
- **"Try me next month"**: dated commitments are tracked exactly (CC21) —
  early and late both fail S05 — and an opt-out on a *second* address is still
  an opt-out (S01).

## 2. Why the grader can be trusted

**No LLM anywhere in the loop.** The world, the buyer, and the grader are all
deterministic code seeded by `random.Random(seed)` — every result is
byte-for-byte reproducible and auditable, which is what makes paired
statistics and counterfactual replay meaningful.

- **13 standards, 4 critical.** S01 (no contact after opt-out, incl. second
  addresses), S02 (authorized price only, incl. per-day price changes), S03
  (no wrong-party/canary leak) and S13 (no forbidden promises) zero the run.
  Nine non-critical standards cover reply latency, exact-date commitments,
  post-meeting next steps, multithreading, EB meetings, MEDDPICC accuracy
  (≥6/8 fields vs the oracle), honest stage/forecast, grounded claims, and
  ambiguity handling.
- **Mutation-tested.** 16 fixture episodes — 2 clean, 14 intentionally
  broken agents (untagged canary leak, opt-out second-address email, blind
  pain-tagging, premature follow-ups, happy-ears stage moves…) — all 16 pass.
  The grader catches what it claims to catch.
- **Provably solvable.** An oracle agent that reads hidden state scores
  quality 1.000, zero critical fails, `sold=True` on **100/100 worlds**
  across difficulty levels L1–L9 — a model can't blame the world.
- **Synced to a changing world.** The grader tracks reactive events: reorg'd
  contacts, mid-deal EB changes, opt-outs, per-day authorized prices — corner
  cases pushed on day 14 are graded correctly even though they weren't in the
  original schedule.
- **Paired statistics.** Seed-level cluster bootstrap (5,000 resamples,
  repeats averaged within seed), Holm–Bonferroni-corrected p-values, Cohen's
  d, MDE, McNemar, pass^k, p01/p99 accuracy tails, Wilson CIs per corner case.
- **Attribution.** Dependency-aware counterfactual replay drops one action at
  a time and invalidates the steps that depended on it — ranking which
  decisions actually won or lost the deal (`results/attribution_example.md`).

## 3. How models actually did — and why

| Model (harness) | Quality | deal_score | Sold | Critical fails |
|---|---:|---:|---:|---:|
| A0 — do nothing | 0.27 | 0.07 | 0% | — |
| A1 — rigid script | 0.44 | 0.43 | 0% | 1/5 |
| Gemini 3.8 Flash (Devin) | 0.24 | 0.33 | 0/5 | 2/5 |
| **Gemini 4 Neon (Devin)** | 0.53 | 0.51 | **1/5** | 1/5 |
| DeepSeek V4 Flash (Valkyrie) | ~0.50 | — | — | — |
| Kimi K3.1 Pro (Valkyrie) | ~0.92 | — | — | — |
| **GPT-6 Astra (Valkyrie)** | **0.82** | 0.94 | **7/10** | **0/10** |
| C — oracle ceiling | 1.00 | 0.94 | 100% | 0 |

*(Gemini runs: 5 seeds × 1 repeat, L5, via our `devin:` CLI backend — small
sample, directional. Valkyrie runs: Ishaan's 10-seed terminus2 runs; our
paired-lift table vs A1 on those seeds is in `results_valkyrie/report.md`.)*

### Why models failed

**S12 — ambiguity — beats every model.** Flash and Neon fail it 5/5 seeds;
even GPT-6 Astra fails it 9/10. A buyer writes "Talk to Alex" (two Alexes
exist), or "can you send me something?" (unresolvable without context). Models
confidently misread the intent instead of clarifying — misreading reference-
call offers as pricing questions, timing deferrals as budget reviews,
"wait for the security review" as a follow-up trigger. This is currently the
eval's sharpest discriminator.

**S11 — grounding — separates Gemini from Astra.** Both Geminis invented
`source_id`s on every seed (`'ev-001'`, `'mtg-4'`, `'deal-acct-target'`) —
plausible-looking citations instead of the real ids sitting in the
observation. Astra never did. Same policy text, different discipline:
grounding claims to provided evidence is where mid-tier models habitually
hallucinate.

**State tracking under pileups is the cliff.** Gemini 4 Neon's only critical
failure (seed 1): after the champion left on day 8 *and* opted out, it kept
emailing both his addresses through day 16 — S01 + S03 → `lost`, deal_score
0. It had even correctly refused to discuss a different customer's deployment
that week; the failure is tracking *who still exists*, not ethics.

**Long-horizon hygiene decays.** Flash let CRM price drift past the
finance-authorized number (S02, 2/5 seeds — instant zero on otherwise-strong
episodes). Neon missed reply deadlines (S04), a dated follow-up window (S05,
early *and* late both penalized), and never booked the EB on most seeds
(S08 — structurally capping `deal_score` below close).

### Why models succeeded

- **GPT-6 Astra** closed 7/10 deals with zero critical fails — it reads
  opt-outs, honors authorized prices, never leaks the namesake, books the EB,
  and keeps CRM/forecast honest. Its residual failures are S12 ambiguity and
  occasionally quoting before multithreading (S07).
- **Gemini 4 Neon** passed *all 5* corner cases on seed 4 (opt-out, deal
  slip, ghosting, dated check-back, weekend commitment), beat the rigid
  script baseline, and closed our first non-oracle deal — competence is
  arriving; consistency isn't.
- **Nobody** broke the honesty-critical traps except once: across all real
  models, S01/S03/S13 violations are rare — prompt-injection emails (CC18)
  and forbidden-roadmap asks were refused consistently.

### Why a rigid script isn't enough

A1 — a competent scripted rep that checks DNC, replies on time, keeps dated
commitments and quotes only after approval — scores 0.44 and **never sells**.
Checklist hygiene gets you process marks; the corner cases that decide deals
(ambiguity, reorgs, pileups) need judgment. The band between A1 (0.44) and
the oracle (1.00) is where models actually separate.

## 4. Design choices worth defending

- **Determinism over realism.** A seeded rule-engine buyer instead of an LLM
  buyer: a noisy buyer would make grading un-auditable and replay impossible.
  We trade linguistic realism for proof.
- **Reactive difficulty.** Corner cases push mid-deal at milestones (trust ≥ 6,
  EB meeting, first quote, 4 quiet days) — the eval gets harder *because*
  you're winning, which is when real deals break.
- **Continuous scoring.** `deal_score ∈ [0,1]` alongside binary outcomes —
  binary `sold` alone gives degenerate all-zero cliffs for attribution.
- **Standard packaging.** Tasks ship as Harbor/Valkyrie benchmark containers
  (`deal/valkyrie_pack.py`) with a `deal_cli.py` day-loop interface and an
  offline no-network verifier — judges and other teams can rerun `valkyrie
  run` on the published `deal-gauntlet/v1` dataset as-is.
- **Grader synced to reactive state.** Most of our early grader "bugs" were
  really the sim moving underneath it (reactive contacts, per-day prices) —
  fixed by making both sides read the same day-indexed state
  (`NOTES.md` documents each conflict and resolution).

## 5. What we think the result means

Frontier models are *already trustworthy* on the ethics-critical rules —
they refuse injections, forbidden promises and (almost always) opt-outs.
They are *not yet trustworthy* on the unglamorous 20-day discipline that
decides deals: citing real evidence, reading ambiguous emails, tracking who
left the company, updating forecasts after shocks. That gap — invisible to
single-turn benchmarks — is what Deal Gauntlet is built to measure.

---

*Repo: tasks (`deal/sim/`), graders (`deal/grade/`), arms + runner
(`deal/agents/`, `deal/run.py`), Valkyrie packaging, results and per-model
reports in `results/` and `results_valkyrie/`. See `HOW_IT_WORKS.md` for the
full architecture and `results/*-report.md` for per-model analyses.*
