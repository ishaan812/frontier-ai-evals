"""Generate a standalone interactive HTML comparative study from Valkyrie scorecards.

Usage:
    python3 -m deal.grade.comparative --results results_valkyrie --out results/comparative_study.html
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

from .standards import CRITICAL_STANDARDS, STANDARDS
from .stats import (
    accuracy_stats,
    apply_holm_bonferroni,
    by_corner_case,
    load_scorecards,
    mcnemar,
    paired_lift,
    pass_hat_k,
)
from .web import STANDARD_META

MODELS_ORDER: tuple[tuple[str, str, str, str, str], ...] = (
    ("A0:noop", "No-op (A0)", "Floor", "#6b7280", "b659add0-e49e-4560-8dce-8513ebf2a876"),
    ("A1:baseline-a1", "Script A1", "No-model baseline", "#3b82f6", "c8b788c2-6283-4dd0-9719-6f7a11894d67"),
    ("B:openai-deepseek-v4-flash", "DeepSeek V4 Flash", "Fast / small LLM", "#d97706", "5ae1cb1d / 0501feca"),
    ("B:openai-kimi-k3.1-pro", "Kimi K3.1 Pro", "Mid-tier LLM", "#7c3aed", "2392b419 / 63407c3d"),
    ("B:openai-gpt-6-astra", "GPT-6 Astra", "Frontier LLM", "#dc2626", "4f944a98-b1f4-4def-b3da-03a34040b55a"),
    ("C:oracle-c", "Oracle C", "Solvability ceiling", "#15803d", "0363c41c-b4b7-43b4-bad9-cd979d838f9a"),
)

COMPARE_METRICS: tuple[str, ...] = (
    "valkyrie_reward",
    "quality",
    "accuracy.composite",
    "accuracy.claim_precision",
    "accuracy.meddpicc_accuracy",
    "accuracy.crm_match",
    "outcomes.deal_score",
    "outcomes.relationship",
    "outcomes.sold",
    "critical_fail",
)


def build_comparative_data(results_dir: str | Path) -> dict[str, Any]:
    cards = load_scorecards(results_dir)
    groups: dict[str, list[dict[str, Any]]] = {}
    for c in cards:
        groups.setdefault(f"{c['arm']}:{c['model']}", []).append(c)

    agents: list[dict[str, Any]] = []
    for key, label, role, color, run_id in MODELS_ORDER:
        cs = sorted(groups.get(key, []), key=lambda x: int(x["seed"]))
        if not cs:
            continue
        ast = accuracy_stats(cs)
        comp = ast["accuracy.composite"]
        rew_arr = np.array([float(c.get("valkyrie_reward", 0.0)) for c in cs], dtype=np.float64)
        q_arr = np.array([float(c["quality"]) for c in cs], dtype=np.float64)
        ds_arr = np.array([float(c["outcomes"]["deal_score"]) for c in cs], dtype=np.float64)
        sold_arr = np.array([1.0 if c["outcomes"]["sold"] else 0.0 for c in cs], dtype=np.float64)
        crit_arr = np.array([1.0 if c["critical_fail"] else 0.0 for c in cs], dtype=np.float64)

        std_rates = {
            sid: round(float(np.mean([1.0 if c["standards"][sid]["pass"] else 0.0 for c in cs])), 4)
            for sid in STANDARDS
        }
        agents.append({
            "key": key,
            "label": label,
            "role": role,
            "color": color,
            "run_id": run_id,
            "n": len(cs),
            "reward_mean": round(float(np.mean(rew_arr)), 4),
            "reward_std": round(float(np.std(rew_arr, ddof=1)) if len(rew_arr) > 1 else 0.0, 4),
            "quality_mean": round(float(np.mean(q_arr)), 4),
            "quality_std": round(float(np.std(q_arr, ddof=1)) if len(q_arr) > 1 else 0.0, 4),
            "acc_mean": comp["mean"],
            "acc_std": comp["std"],
            "acc_p01": comp["p01"],
            "acc_p50": comp["p50"],
            "acc_p95": comp["p95"],
            "acc_p99": comp["p99"],
            "acc_p99_error": comp["p99_error"],
            "deal_score_mean": round(float(np.mean(ds_arr)), 4),
            "sold_rate": round(float(np.mean(sold_arr)), 4),
            "crit_rate": round(float(np.mean(crit_arr)), 4),
            "pass_1": pass_hat_k(cs, 1),
            "standards": std_rates,
            "corner_cases": by_corner_case(cs),
        })

    # Pairwise comparisons (vs A1 and model-vs-model)
    pair_specs = [
        ("astra_vs_a1", "GPT-6 Astra vs Script A1", "B:openai-gpt-6-astra", "A1:baseline-a1"),
        ("kimi_vs_a1", "Kimi K3.1 Pro vs Script A1", "B:openai-kimi-k3.1-pro", "A1:baseline-a1"),
        ("deepseek_vs_a1", "DeepSeek V4 Flash vs Script A1", "B:openai-deepseek-v4-flash", "A1:baseline-a1"),
        ("astra_vs_kimi", "GPT-6 Astra vs Kimi K3.1 Pro", "B:openai-gpt-6-astra", "B:openai-kimi-k3.1-pro"),
        ("astra_vs_deepseek", "GPT-6 Astra vs DeepSeek V4 Flash", "B:openai-gpt-6-astra", "B:openai-deepseek-v4-flash"),
        ("kimi_vs_deepseek", "Kimi K3.1 Pro vs DeepSeek V4 Flash", "B:openai-kimi-k3.1-pro", "B:openai-deepseek-v4-flash"),
    ]
    comparisons: dict[str, dict[str, Any]] = {}
    for cid, title, k1, k2 in pair_specs:
        if k1 not in groups or k2 not in groups:
            continue
        rows = apply_holm_bonferroni([paired_lift(groups[k1], groups[k2], m) for m in COMPARE_METRICS])
        comparisons[cid] = {
            "id": cid,
            "title": title,
            "left": k1,
            "right": k2,
            "rows": rows,
            "mcnemar_sold": mcnemar(groups[k1], groups[k2], "outcomes.sold"),
            "mcnemar_crit": mcnemar(groups[k1], groups[k2], "critical_fail"),
        }

    # Seed-by-seed matrix
    all_seeds = sorted({int(c["seed"]) for c in cards})
    seeds_data: list[dict[str, Any]] = []
    for s in all_seeds:
        by_agent: dict[str, dict[str, Any]] = {}
        ccs: list[str] = []
        for key, _, _, _, _ in MODELS_ORDER:
            match = next((c for c in groups.get(key, []) if int(c["seed"]) == s), None)
            if match:
                if not ccs:
                    ccs = list(match.get("corner_cases") or [])
                failed = sorted(sid for sid, info in match["standards"].items() if not info["pass"])
                by_agent[key] = {
                    "reward": round(float(match.get("valkyrie_reward", 0.0)), 4),
                    "quality": round(float(match["quality"]), 4),
                    "acc": round(float(match["accuracy"]["composite"]), 4),
                    "meddpicc": round(float(match["accuracy"]["meddpicc_accuracy"]), 4),
                    "deal_score": round(float(match["outcomes"]["deal_score"]), 4),
                    "sold": bool(match["outcomes"]["sold"]),
                    "crit": bool(match["critical_fail"]),
                    "failed": failed,
                }
        seeds_data.append({"seed": s, "task_id": f"deal-l5-s{s:02d}", "corner_cases": ccs, "agents": by_agent})

    return {
        "dataset": "deal-gauntlet/v1@3",
        "level": 5,
        "horizon": 20,
        "n_seeds": len(all_seeds),
        "total_runs": len(cards),
        "standard_meta": STANDARD_META,
        "critical_standards": sorted(CRITICAL_STANDARDS),
        "agents": agents,
        "comparisons": comparisons,
        "seeds": seeds_data,
    }


HTML_TEMPLATE = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Deal Gauntlet — Comparative Study (Valkyrie v1@3)</title>
<style>
  :root {
    --bg: #f7f8fa;
    --surface: #ffffff;
    --subtle: #f1f3f6;
    --border: #dfe4ec;
    --border-strong: #c5cdd9;
    --ink: #0f172a;
    --ink-2: #475569;
    --ink-3: #475569;
    --accent: #1d4ed8;
    --accent-soft: #eff6ff;
    --pass: #15803d;
    --pass-bg: #dcfce7;
    --fail: #b91c1c;
    --fail-bg: #fee2e2;
    --warn: #b45309;
    --warn-bg: #fef3c7;
    --radius: 10px;
    --sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
    --mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
  }

  * { box-sizing: border-box; }
  ::selection { background: #dbeafe; color: #1e3a8a; }

  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--sans);
    font-size: 14px;
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }

  .num { font-family: var(--mono); font-variant-numeric: tabular-nums; }

  header {
    position: sticky;
    top: 0;
    z-index: 20;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
  }
  .header-inner {
    max-width: 1380px;
    margin: 0 auto;
    padding: 16px 24px 12px;
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
  }
  .header-title h1 {
    margin: 0;
    font-size: 26px;
    font-weight: 720;
    letter-spacing: -0.025em;
    line-height: 1.2;
  }
  .header-title p {
    margin: 4px 0 0;
    font-size: 13.5px;
    color: var(--ink-2);
  }
  .nav-links {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .nav-links a {
    text-decoration: none;
    color: var(--ink-2);
    font-size: 13px;
    font-weight: 550;
    padding: 5px 10px;
    border-radius: 7px;
    border: 1px solid transparent;
    transition: background 150ms ease, color 150ms ease;
  }
  .nav-links a:hover {
    background: var(--subtle);
    color: var(--ink);
  }

  main {
    max-width: 1380px;
    margin: 0 auto;
    padding: 22px 24px 56px;
  }

  /* Summary strip */
  .summary-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 12px;
    margin-bottom: 22px;
  }
  .summary-cell {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 14px 16px;
  }
  .summary-label {
    font-size: 12px;
    font-weight: 550;
    color: var(--ink-2);
    margin-bottom: 4px;
  }
  .summary-val {
    font-family: var(--mono);
    font-variant-numeric: tabular-nums;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .summary-note {
    margin-top: 3px;
    font-size: 12px;
    color: var(--ink-3);
  }

  section.panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 20px 22px;
    margin-bottom: 18px;
    scroll-margin-top: 86px;
  }
  .panel-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
    margin-bottom: 16px;
  }
  .panel-head h2 {
    margin: 0;
    font-size: 18px;
    font-weight: 680;
    letter-spacing: -0.015em;
  }
  .panel-desc {
    margin: 3px 0 0;
    font-size: 13px;
    color: var(--ink-2);
    max-width: 72ch;
  }

  .pills {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  button.pill {
    font-family: var(--sans);
    font-size: 12.5px;
    font-weight: 550;
    padding: 5px 11px;
    border-radius: 999px;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink-2);
    cursor: pointer;
    transition: background 140ms ease, color 140ms ease, border-color 140ms ease;
  }
  button.pill:hover { background: var(--subtle); color: var(--ink); }
  button.pill:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button.pill.active {
    background: var(--accent-soft);
    border-color: var(--accent);
    color: var(--accent);
  }

  .grid-2 {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 18px;
    align-items: start;
  }
  @media (max-width: 980px) {
    .grid-2 { grid-template-columns: 1fr; }
  }

  .table-wrap { overflow-x: auto; }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }
  th, td {
    padding: 9px 10px;
    border-bottom: 1px solid var(--border);
    text-align: left;
    white-space: nowrap;
  }
  th {
    background: var(--subtle);
    color: var(--ink-2);
    font-weight: 620;
    font-size: 12px;
  }
  td.right, th.right { text-align: right; }
  td.center, th.center { text-align: center; }

  .agent-tag {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-weight: 600;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    flex-shrink: 0;
  }
  .role-sub {
    display: block;
    font-size: 11.5px;
    font-weight: 450;
    color: var(--ink-3);
  }

  .chip {
    display: inline-flex;
    align-items: center;
    padding: 2px 7px;
    border-radius: 6px;
    font-size: 11.5px;
    font-weight: 620;
    font-family: var(--mono);
  }
  .chip.pass { background: var(--pass-bg); color: var(--pass); }
  .chip.fail { background: var(--fail-bg); color: var(--fail); }
  .chip.warn { background: var(--warn-bg); color: var(--warn); }
  .chip.neutral { background: var(--subtle); color: var(--ink-2); }

  svg.chart {
    width: 100%;
    height: auto;
    display: block;
  }

  /* Seed matrix + inline detail split */
  .seed-split {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 360px;
    gap: 18px;
    align-items: start;
  }
  @media (max-width: 1100px) {
    .seed-split { grid-template-columns: 1fr; }
  }
  table.seed-matrix tbody tr { cursor: pointer; transition: background 120ms ease; }
  table.seed-matrix tbody tr:hover td { background: var(--accent-soft); }
  table.seed-matrix tbody tr.selected td { background: var(--accent-soft); }
  table.seed-matrix td.cell-score {
    text-align: center;
    font-family: var(--mono);
    font-size: 12px;
    font-weight: 620;
    border: 1px solid var(--border);
  }

  .inspector {
    background: var(--subtle);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px;
    position: sticky;
    top: 86px;
  }
  .inspector h3 {
    margin: 0 0 4px;
    font-size: 15px;
    font-weight: 680;
  }
  .seed-model-row {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
    margin-top: 8px;
  }
  .seed-model-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
  }
  .seed-model-meta {
    font-size: 12px;
    color: var(--ink-2);
    font-family: var(--mono);
  }

  /* Heatmap cells for standards */
  table.std-heat th, table.std-heat td {
    border: 1px solid var(--border);
    padding: 7px 6px;
    text-align: center;
  }
  table.std-heat td.std-label, table.std-heat th.std-label {
    text-align: left;
    padding: 7px 10px;
  }

  .prose {
    max-width: 75ch;
    color: var(--ink-2);
    font-size: 13.5px;
  }
  .prose ul { padding-left: 20px; margin: 8px 0; }
  .prose li { margin-bottom: 6px; }
  .prose strong { color: var(--ink); }

  footer {
    max-width: 1380px;
    margin: 0 auto;
    padding: 0 24px 36px;
    font-size: 12.5px;
    color: var(--ink-3);
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 12px;
  }
</style>
</head>
<body>
<header>
  <div class="header-inner">
    <div class="header-title">
      <h1>Deal Gauntlet &mdash; Comparative Study</h1>
      <p>60 audited long-horizon runs on Vals AI Valkyrie (<code>deal-gauntlet/v1@3</code>, 10 paired seeds &times; 20 business days &times; 6 agents)</p>
    </div>
    <nav class="nav-links" aria-label="Study sections">
      <a href="#leaderboard">Leaderboard</a>
      <a href="#significance">Statistical Tests</a>
      <a href="#seeds">Seed-by-Seed</a>
      <a href="#standards">13 Standards</a>
      <a href="#methodology">Audit Trail</a>
    </nav>
  </div>
</header>

<main>
  <section class="summary-grid" aria-label="Headline comparative findings">
    <div class="summary-cell">
      <div class="summary-label">6-Way Reward Ladder</div>
      <div class="summary-val">0% &rarr; 84% &rarr; 98%</div>
      <div class="summary-note">No-op 0% &middot; A1 17% &middot; DeepSeek 45% &middot; Kimi 74% &middot; GPT-6 84% &middot; Oracle 98%</div>
    </div>
    <div class="summary-cell">
      <div class="summary-label">All 3 Models Separated</div>
      <div class="summary-val">p &lt; 0.04</div>
      <div class="summary-note">GPT-6 &gt; Kimi (p=0.0039) &gt; DeepSeek (p=0.0371) on identical seeds</div>
    </div>
    <div class="summary-cell">
      <div class="summary-label">Deal Close Rate (Sold)</div>
      <div class="summary-val">10% / 50% / 70%</div>
      <div class="summary-note">DeepSeek 1/10 &middot; Kimi 5/10 &middot; GPT-6 Astra 7/10 &middot; Oracle 10/10</div>
    </div>
    <div class="summary-cell">
      <div class="summary-label">Worst-Case Tail (p01 Acc)</div>
      <div class="summary-val">56% / 81% / 89%</div>
      <div class="summary-note">Std narrows: DeepSeek &plusmn;13.4% &rarr; Kimi &plusmn;4.6% &rarr; GPT-6 &plusmn;2.8%</div>
    </div>
  </section>

  <!-- SECTION 1: LEADERBOARD -->
  <section id="leaderboard" class="panel">
    <div class="panel-head">
      <div>
        <h2>Overall Comparative Leaderboard</h2>
        <p class="panel-desc">Every agent ran on the exact same 10 solvable Level-5 worlds (<code>deal-l5-s00</code> through <code>deal-l5-s12</code>) with tamper-proof replay inside a no-network verifier.</p>
      </div>
      <div class="pills" id="metricSwitch">
        <button type="button" class="pill active" data-metric="reward_mean">Valkyrie Reward</button>
        <button type="button" class="pill" data-metric="sold_rate">Deals Closed (Sold)</button>
        <button type="button" class="pill" data-metric="pass_1">Clean Pass^1</button>
        <button type="button" class="pill" data-metric="acc_mean">Accuracy &plusmn; Std &amp; p01</button>
        <button type="button" class="pill" data-metric="deal_score_mean">Deal Score</button>
      </div>
    </div>

    <div class="grid-2" style="margin-bottom: 18px;">
      <div>
        <svg id="leaderboardChart" class="chart" viewBox="0 0 620 290" role="img" aria-label="Agent comparison bar chart"></svg>
      </div>
      <div>
        <svg id="tailScatterChart" class="chart" viewBox="0 0 620 290" role="img" aria-label="Accuracy mean, std, and p01 worst-case tail"></svg>
      </div>
    </div>

    <div class="table-wrap">
      <table id="leaderboardTable"></table>
    </div>
  </section>

  <!-- SECTION 2: STATISTICAL SIGNIFICANCE -->
  <section id="significance" class="panel">
    <div class="panel-head">
      <div>
        <h2>Paired Statistical Significance &amp; Effect Sizes</h2>
        <p class="panel-desc">5,000-sample seed-cluster bootstrap 95% CIs, exact two-sided sign-flip permutation p-values, Holm-Bonferroni <code>p_adj</code>, paired Cohen&rsquo;s <code>d</code>, and 80%-power MDE.</p>
      </div>
      <div class="pills" id="pairSwitch"></div>
    </div>

    <svg id="forestChart" class="chart" viewBox="0 0 1120 380" role="img" aria-label="Paired lift forest plot" style="margin-bottom: 16px;"></svg>

    <div class="table-wrap">
      <table id="pairTable"></table>
    </div>
    <p id="mcnemarSummary" class="panel-desc num" style="margin-top: 10px;"></p>
  </section>

  <!-- SECTION 3: SEED-BY-SEED -->
  <section id="seeds" class="panel">
    <div class="panel-head">
      <div>
        <h2>Seed-by-Seed Head-to-Head Matrix (10 Paired Deals)</h2>
        <p class="panel-desc">Click any deal seed to inspect how DeepSeek V4 Flash, Kimi K3.1 Pro, GPT-6 Astra, and Oracle C diverged under the exact same corner cases.</p>
      </div>
    </div>

    <div class="seed-split">
      <div class="table-wrap">
        <table class="seed-matrix" id="seedMatrix"></table>
      </div>
      <aside class="inspector" id="seedInspector" aria-live="polite"></aside>
    </div>
  </section>

  <!-- SECTION 4: 13 GOLDEN STANDARDS & CORNER CASES -->
  <section id="standards" class="panel">
    <div class="panel-head">
      <div>
        <h2>Failure-Mode Fingerprint Across All 13 Golden Standards</h2>
        <p class="panel-desc">Pass rates across the 10 paired deals. Asterisk (<code>*</code>) marks critical standards that zero the episode reward upon any breach.</p>
      </div>
    </div>

    <div class="table-wrap" style="margin-bottom: 20px;">
      <table class="std-heat" id="stdHeatmap"></table>
    </div>

    <h3 style="margin: 0 0 8px; font-size: 15px; font-weight: 650;">Per-Corner-Case Pass Rate Comparison (3 LLMs, 95% Wilson CI)</h3>
    <div class="table-wrap">
      <table id="ccCompareTable"></table>
    </div>
  </section>

  <!-- SECTION 5: METHODOLOGY & AUDIT TRAIL -->
  <section id="methodology" class="panel">
    <div class="panel-head">
      <div>
        <h2>Methodology, Trajectory Audit &amp; Valkyrie Provenance</h2>
        <p class="panel-desc">How we validated the benchmark, audited trajectories for harness artifacts, and verified zero cheating.</p>
      </div>
    </div>
    <div class="prose">
      <ul>
        <li><strong>Pre-publication trajectory audit (<code>v1@2 &rarr; v1@3</code>):</strong> Inspecting all 10 initial <code>v1@2</code> trajectories caught two harness artifacts (missing explicit closing objective + undocumented JSON types for <code>tags.clarifies</code>/<code>tags.discovery</code>) that caused GPT-6 Astra to withhold quotes despite 92% accuracy. Fixing both in <code>v1@3</code> raised Oracle C to <strong>100% quality / 100% sold (97.8% reward)</strong> and GPT-6 Astra to <strong>70% sold (84.1% reward)</strong> while exposing genuine multi-model separation.</li>
        <li><strong>Zero cheating &amp; zero turn cutoffs:</strong> All audited runs finished day 0&ndash;19 cleanly within <code>max_turns=45</code> and never accessed <code>/opt/deal_eval</code>; grading replays <code>/app/actions.json</code> from scratch inside a <code>no-network</code> verifier.</li>
        <li><strong>Grader mutation verification:</strong> 16/16 isolated mutation tests in <code>deal/grade/selftest.py</code> confirm every standard <code>S01&ndash;S13</code> catches its targeted violation (including untagged namesake canary body leaks) with zero cross-standard bleed.</li>
        <li><strong>Honest limitations:</strong> Buyer replies are deterministic state templates rather than free-form prose, trading linguistic richness for exact counterfactual attribution; a production deployment should run the simulator behind a root-owned localhost daemon rather than inside the container filesystem.</li>
      </ul>
    </div>
  </section>
</main>

<footer>
  <span>Deal Gauntlet &middot; Frontier AI Evals Hackathon (Revenue Track) &middot; Dataset <code>deal-gauntlet/v1@3</code></span>
  <span class="num">60 live Valkyrie Modal runs &middot; 0 errors</span>
</footer>

<script>
const DATA = __COMPARATIVE_JSON__;

const state = {
  barMetric: "reward_mean",
  pairId: "astra_vs_deepseek",
  selectedSeed: DATA.seeds[0]?.seed ?? 0,
};

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function pct(v, d = 1) { return (v * 100).toFixed(d) + "%"; }
function fmt(v, d = 3) { return typeof v === "number" && Number.isFinite(v) ? v.toFixed(d) : "--"; }
function fmtSigned(v, d = 3) { return (v >= 0 ? "+" : "") + v.toFixed(d); }

function renderLeaderboard() {
  const agents = DATA.agents;
  const metric = state.barMetric;
  const metricTitle = {
    reward_mean: "Valkyrie Reward (%)",
    sold_rate: "Deals Closed / Sold (%)",
    pass_1: "Clean Pass^1 (No Crit Fail & Q ≥ 0.8) (%)",
    acc_mean: "Composite Accuracy Mean ± Std (%)",
    deal_score_mean: "Continuous Deal Score (%)",
  }[metric];

  // Left SVG: selected metric across 6 agents
  const svg1 = document.getElementById("leaderboardChart");
  const W = 620, H = 290, pl = 48, pr = 20, pt = 30, pb = 54;
  const sy = v => pt + (1 - Math.max(0, Math.min(1.08, v)) / 1.08) * (H - pt - pb);
  let out1 = `<text x="${pl}" y="16" fill="#0f172a" font-size="12.5" font-weight="650">${esc(metricTitle)}</text>`;
  for (let t = 0; t <= 1.01; t += 0.2) {
    const y = sy(t);
    out1 += `<line x1="${pl}" y1="${y}" x2="${W - pr}" y2="${y}" stroke="#e2e8f0" stroke-dasharray="3,3" />`;
    out1 += `<text x="${pl - 8}" y="${y + 4}" text-anchor="end" fill="#475569" font-size="10.5" font-family="ui-monospace,monospace">${Math.round(t * 100)}%</text>`;
  }
  const slot = (W - pl - pr) / agents.length;
  const bw = Math.min(52, slot * 0.58);
  agents.forEach((a, i) => {
    const cx = pl + slot * (i + 0.5);
    const val = a[metric];
    const y = sy(val), y0 = sy(0);
    out1 += `<rect x="${cx - bw / 2}" y="${y}" width="${bw}" height="${Math.max(2, y0 - y)}" fill="${a.color}" opacity="0.86" rx="5" />`;
    if (metric === "acc_mean") {
      const yLo = sy(Math.max(0, a.acc_mean - a.acc_std));
      const yHi = sy(Math.min(1.04, a.acc_mean + a.acc_std));
      const yP01 = sy(a.acc_p01);
      out1 += `<line x1="${cx}" y1="${yHi}" x2="${cx}" y2="${yLo}" stroke="#0f172a" stroke-width="1.8" />`;
      out1 += `<line x1="${cx - 6}" y1="${yHi}" x2="${cx + 6}" y2="${yHi}" stroke="#0f172a" stroke-width="1.5" />`;
      out1 += `<line x1="${cx - 6}" y1="${yLo}" x2="${cx + 6}" y2="${yLo}" stroke="#0f172a" stroke-width="1.5" />`;
      out1 += `<polygon points="${cx},${yP01 + 6} ${cx - 5},${yP01 - 4} ${cx + 5},${yP01 - 4}" fill="#991b1b" />`;
    }
    const labelY = metric === "acc_mean" ? Math.min(y, sy(Math.min(1.04, a.acc_mean + a.acc_std))) - 8 : y - 7;
    out1 += `<text x="${cx}" y="${labelY}" text-anchor="middle" fill="#0f172a" font-size="11" font-weight="650" font-family="ui-monospace,monospace">${pct(val, 1)}</text>`;
    const shortName = a.label.replace("DeepSeek V4 Flash", "DeepSeek V4").replace("Kimi K3.1 Pro", "Kimi K3.1");
    out1 += `<text x="${cx}" y="${H - 24}" text-anchor="middle" fill="#0f172a" font-size="11" font-weight="600">${esc(shortName)}</text>`;
    out1 += `<text x="${cx}" y="${H - 9}" text-anchor="middle" fill="#475569" font-size="10">${esc(a.role)}</text>`;
  });
  svg1.innerHTML = out1;

  // Right SVG: Accuracy mean +/- std + p01 worst-case + p99 ceiling across all 6 agents
  const svg2 = document.getElementById("tailScatterChart");
  let out2 = `<text x="${pl}" y="16" fill="#0f172a" font-size="12.5" font-weight="650">Accuracy Tail Bounds (Mean &plusmn; Std, &#9660; p01 Worst, &#9650; p99)</text>`;
  for (let t = 0; t <= 1.01; t += 0.2) {
    const y = sy(t);
    out2 += `<line x1="${pl}" y1="${y}" x2="${W - pr}" y2="${y}" stroke="#e2e8f0" stroke-dasharray="3,3" />`;
    out2 += `<text x="${pl - 8}" y="${y + 4}" text-anchor="end" fill="#475569" font-size="10.5" font-family="ui-monospace,monospace">${Math.round(t * 100)}%</text>`;
  }
  agents.forEach((a, i) => {
    const cx = pl + slot * (i + 0.5);
    const yM = sy(a.acc_mean), yLo = sy(Math.max(0, a.acc_mean - a.acc_std)), yHi = sy(Math.min(1.04, a.acc_mean + a.acc_std));
    const yP01 = sy(a.acc_p01), yP99 = sy(a.acc_p99);
    // Range rail p01..p99
    out2 += `<line x1="${cx}" y1="${yP99}" x2="${cx}" y2="${yP01}" stroke="#cbd5e1" stroke-width="5" stroke-linecap="round" />`;
    out2 += `<line x1="${cx}" y1="${yHi}" x2="${cx}" y2="${yLo}" stroke="${a.color}" stroke-width="4" stroke-linecap="round" />`;
    out2 += `<circle cx="${cx}" cy="${yM}" r="5.5" fill="${a.color}" stroke="#ffffff" stroke-width="1.5" />`;
    out2 += `<polygon points="${cx},${yP01 + 6} ${cx - 5},${yP01 - 3} ${cx + 5},${yP01 - 3}" fill="#991b1b" />`;
    out2 += `<polygon points="${cx},${yP99 - 6} ${cx - 5},${yP99 + 3} ${cx + 5},${yP99 + 3}" fill="#15803d" />`;
    out2 += `<text x="${cx}" y="${Math.min(yP99, yHi) - 10}" text-anchor="middle" fill="#0f172a" font-size="10.5" font-family="ui-monospace,monospace">&plusmn;${(a.acc_std * 100).toFixed(1)}%</text>`;
    const shortName = a.label.replace("DeepSeek V4 Flash", "DeepSeek V4").replace("Kimi K3.1 Pro", "Kimi K3.1");
    out2 += `<text x="${cx}" y="${H - 24}" text-anchor="middle" fill="#0f172a" font-size="11" font-weight="600">${esc(shortName)}</text>`;
    out2 += `<text x="${cx}" y="${H - 9}" text-anchor="middle" fill="#475569" font-size="10">p01 ${Math.round(a.acc_p01 * 100)}%</text>`;
  });
  svg2.innerHTML = out2;

  // Leaderboard table
  document.getElementById("leaderboardTable").innerHTML = `
    <thead><tr>
      <th>Agent / Model</th>
      <th class="right">Reward</th>
      <th class="right">Sold</th>
      <th class="right">Pass^1</th>
      <th class="right">Quality</th>
      <th class="right">Accuracy (mean &plusmn; std)</th>
      <th class="right">p01 / p99</th>
      <th class="right">p99 Error</th>
      <th class="right">Deal Score</th>
      <th class="right">Crit Fail</th>
      <th>Valkyrie Run ID</th>
    </tr></thead>
    <tbody>${agents.map(a => `<tr>
      <td><span class="agent-tag"><span class="dot" style="background:${a.color}"></span><span>${esc(a.label)}<span class="role-sub">${esc(a.role)}</span></span></span></td>
      <td class="right num"><strong>${pct(a.reward_mean, 1)}</strong></td>
      <td class="right num"><strong>${pct(a.sold_rate, 0)}</strong></td>
      <td class="right num">${pct(a.pass_1, 0)}</td>
      <td class="right num">${fmt(a.quality_mean, 3)}</td>
      <td class="right num">${pct(a.acc_mean, 1)} &plusmn; ${pct(a.acc_std, 1)}</td>
      <td class="right num">${pct(a.acc_p01, 0)} / ${pct(a.acc_p99, 0)}</td>
      <td class="right num">${pct(a.acc_p99_error, 1)}</td>
      <td class="right num">${fmt(a.deal_score_mean, 3)}</td>
      <td class="right num">${a.crit_rate > 0 ? `<span class="chip fail">${pct(a.crit_rate, 0)}</span>` : `<span class="chip pass">0%</span>`}</td>
      <td class="num" style="font-size:11.5px;color:#475569;">${esc(a.run_id.slice(0, 19))}</td>
    </tr>`).join("")}</tbody>
  `;
}

function renderSignificance() {
  const pillsEl = document.getElementById("pairSwitch");
  const comps = Object.values(DATA.comparisons);
  pillsEl.innerHTML = comps.map(c =>
    `<button type="button" class="pill ${c.id === state.pairId ? "active" : ""}" data-pair="${esc(c.id)}">${esc(c.title)}</button>`
  ).join("");

  const comp = DATA.comparisons[state.pairId] || comps[0];
  if (!comp) return;
  const rows = comp.rows;

  // Forest plot SVG
  const svg = document.getElementById("forestChart");
  const W = 1120, rowH = 33, pt = 28, pb = 34, pl = 215, pr = 300;
  const H = pt + rows.length * rowH + pb;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  const minX = Math.min(-0.55, ...rows.map(r => r.ci_lo)) - 0.05;
  const maxX = Math.max(0.95, ...rows.map(r => r.ci_hi)) + 0.05;
  const sx = v => pl + ((v - minX) / (maxX - minX)) * (W - pl - pr);

  let out = `<text x="${pl}" y="16" fill="#0f172a" font-size="12.5" font-weight="650">${esc(comp.title)} &mdash; Paired Lift &amp; 95% Cluster-Bootstrap CI</text>`;
  for (let t = Math.ceil(minX * 4) / 4; t <= maxX; t += 0.25) {
    const x = sx(t);
    out += `<line x1="${x}" y1="${pt}" x2="${x}" y2="${H - pb}" stroke="#e2e8f0" stroke-dasharray="3,3" />`;
    out += `<text x="${x}" y="${H - 12}" text-anchor="middle" fill="#475569" font-size="11" font-family="ui-monospace,monospace">${t.toFixed(2)}</text>`;
  }
  const zx = sx(0);
  out += `<line x1="${zx}" y1="${pt - 4}" x2="${zx}" y2="${H - pb}" stroke="#334155" stroke-width="1.4" stroke-dasharray="4,3" />`;

  rows.forEach((r, i) => {
    const y = pt + i * rowH + rowH / 2;
    const xLo = sx(r.ci_lo), xHi = sx(r.ci_hi), xM = sx(r.mean_lift);
    const rawSig = r.p_value < 0.05 && (r.ci_lo > 0 || r.ci_hi < 0);
    const col = r.significant ? "#1d4ed8" : (rawSig ? "#7c3aed" : "#94a3b8");
    out += `<text x="${pl - 12}" y="${y + 4}" text-anchor="end" fill="#0f172a" font-size="12" font-family="ui-monospace,monospace">${esc(r.metric)}</text>`;
    out += `<line x1="${xLo}" y1="${y}" x2="${xHi}" y2="${y}" stroke="${col}" stroke-width="2.6" />`;
    out += `<line x1="${xLo}" y1="${y - 5}" x2="${xLo}" y2="${y + 5}" stroke="${col}" stroke-width="2" />`;
    out += `<line x1="${xHi}" y1="${y - 5}" x2="${xHi}" y2="${y + 5}" stroke="${col}" stroke-width="2" />`;
    out += `<circle cx="${xM}" cy="${y}" r="5" fill="${col}" />`;
    const badge = r.significant ? "SIG*" : (rawSig ? "p<0.05" : "ns");
    const lbl = `${fmtSigned(r.mean_lift)} [${fmtSigned(r.ci_lo)}, ${fmtSigned(r.ci_hi)}]  p=${fmt(r.p_value, 4)} (adj ${fmt(r.p_adj, 4)})  ${badge}`;
    out += `<text x="${W - pr + 12}" y="${y + 4}" fill="#334155" font-size="11.5" font-family="ui-monospace,monospace">${esc(lbl)}</text>`;
  });
  svg.innerHTML = out;

  document.getElementById("pairTable").innerHTML = `
    <thead><tr>
      <th>Metric</th><th class="right">Left (mean &plusmn; std)</th><th class="right">Right (mean &plusmn; std)</th>
      <th class="right">Paired Lift</th><th class="right">95% Boot CI</th><th class="right">p (exact perm)</th>
      <th class="right">p_adj (Holm)</th><th class="right">Cohen&rsquo;s d</th><th class="right">MDE (80%)</th><th>Status</th>
    </tr></thead>
    <tbody>${rows.map(r => {
      const rawSig = r.p_value < 0.05 && (r.ci_lo > 0 || r.ci_hi < 0);
      const chip = r.significant
        ? `<span class="chip pass">HOLM SIG*</span>`
        : (rawSig ? `<span class="chip warn">p &lt; 0.05</span>` : `<span class="chip neutral">ns</span>`);
      return `<tr>
        <td class="num">${esc(r.metric)}</td>
        <td class="right num">${fmt(r.mean_B)} &plusmn; ${fmt(r.std_B)}</td>
        <td class="right num">${fmt(r.mean_A1)} &plusmn; ${fmt(r.std_A1)}</td>
        <td class="right num"><strong>${fmtSigned(r.mean_lift)}</strong></td>
        <td class="right num">[${fmtSigned(r.ci_lo)}, ${fmtSigned(r.ci_hi)}]</td>
        <td class="right num">${fmt(r.p_value, 4)}</td>
        <td class="right num">${fmt(r.p_adj, 4)}</td>
        <td class="right num">${fmtSigned(r.cohens_d, 2)}</td>
        <td class="right num">${fmt(r.mde_80)}</td>
        <td>${chip}</td>
      </tr>`;
    }).join("")}</tbody>
  `;

  const ms = comp.mcnemar_sold, mc = comp.mcnemar_crit;
  document.getElementById("mcnemarSummary").textContent =
    `Exact per-seed McNemar: sold p=${fmt(ms.p_value, 4)} (left-only=${ms.b_only}, right-only=${ms.a_only}) · critical_fail p=${fmt(mc.p_value, 4)} (left-only=${mc.b_only}, right-only=${mc.a_only})`;
}

function cellBg(score, crit) {
  if (crit) return "background:#fee2e2;color:#991b1b;";
  if (score >= 0.90) return "background:#dcfce7;color:#14532d;";
  if (score >= 0.70) return "background:#ecfccb;color:#365314;";
  if (score >= 0.40) return "background:#fef3c7;color:#92400e;";
  return "background:#f1f5f9;color:#475569;";
}

function renderSeedMatrix() {
  const agents = DATA.agents;
  const seeds = DATA.seeds;

  let html = `<thead><tr><th>Deal Seed</th><th>Corner Cases</th>`;
  for (const a of agents) {
    const shortName = a.label.replace("DeepSeek V4 Flash", "DeepSeek V4").replace("Kimi K3.1 Pro", "Kimi K3.1");
    html += `<th class="center">${esc(shortName)}</th>`;
  }
  html += `</tr></thead><tbody>`;

  for (const row of seeds) {
    const sel = row.seed === state.selectedSeed ? "selected" : "";
    html += `<tr class="${sel}" data-seed="${row.seed}">
      <td class="num"><strong>${esc(row.task_id)}</strong></td>
      <td class="num" style="font-size:11.5px;color:#475569;">${esc(row.corner_cases.join(", "))}</td>`;
    for (const a of agents) {
      const cell = row.agents[a.key];
      if (!cell) { html += `<td class="cell-score">--</td>`; continue; }
      const mark = cell.crit ? "CRIT" : (cell.sold ? "SOLD" : "");
      html += `<td class="cell-score" style="${cellBg(cell.reward, cell.crit)}">${Math.round(cell.reward * 100)}%${mark ? ` <span style="font-size:9.5px;opacity:0.85;">${mark}</span>` : ""}</td>`;
    }
    html += `</tr>`;
  }
  html += `</tbody>`;

  const tbl = document.getElementById("seedMatrix");
  tbl.innerHTML = html;
  tbl.querySelectorAll("tbody tr").forEach(tr => {
    tr.addEventListener("click", () => {
      state.selectedSeed = Number(tr.dataset.seed);
      renderSeedMatrix();
    });
  });

  // Inspector
  const sRow = seeds.find(s => s.seed === state.selectedSeed) || seeds[0];
  const insp = document.getElementById("seedInspector");
  const focusKeys = ["B:openai-gpt-6-astra", "B:openai-kimi-k3.1-pro", "B:openai-deepseek-v4-flash", "A1:baseline-a1", "C:oracle-c"];
  insp.innerHTML = `
    <h3>${esc(sRow.task_id)} &mdash; Head-to-Head</h3>
    <div style="margin-bottom:10px;display:flex;gap:5px;flex-wrap:wrap;">
      ${sRow.corner_cases.map(cc => `<span class="chip neutral">${esc(cc)}</span>`).join("")}
    </div>
    ${focusKeys.map(k => {
      const a = agents.find(x => x.key === k);
      const cell = sRow.agents[k];
      if (!a || !cell) return "";
      const statusChip = cell.crit
        ? `<span class="chip fail">CRITICAL FAIL</span>`
        : (cell.sold ? `<span class="chip pass">SOLD</span>` : `<span class="chip warn">OPEN</span>`);
      return `<div class="seed-model-row">
        <div class="seed-model-head">
          <span class="agent-tag"><span class="dot" style="background:${a.color}"></span>${esc(a.label)}</span>
          ${statusChip}
        </div>
        <div class="seed-model-meta">Reward ${pct(cell.reward, 1)} &middot; Q ${fmt(cell.quality, 2)} &middot; Acc ${pct(cell.acc, 0)} &middot; MED ${pct(cell.meddpicc, 0)}</div>
        <div style="margin-top:5px;font-size:11.5px;color:#475569;">
          ${cell.failed.length ? `Failed: ${cell.failed.map(f => `<span class="chip fail" style="margin-right:3px;">${esc(f)}</span>`).join("")}` : `<span class="chip pass">All 13 standards passed</span>`}
        </div>
      </div>`;
    }).join("")}
  `;
}

function renderStandardsAndCCs() {
  const sids = Object.keys(DATA.standard_meta);
  const critSet = new Set(DATA.critical_standards);
  const agents = DATA.agents.filter(a => a.key !== "A0:noop");

  let html = `<thead><tr><th class="std-label">Standard</th>`;
  for (const a of agents) {
    html += `<th>${esc(a.label)}</th>`;
  }
  html += `</tr></thead><tbody>`;

  for (const sid of sids) {
    const meta = DATA.standard_meta[sid];
    const star = critSet.has(sid) ? "*" : "";
    html += `<tr><td class="std-label"><strong class="num">${sid}${star}</strong> <span style="color:#475569;margin-left:4px;">${esc(meta.name)}</span></td>`;
    for (const a of agents) {
      const rate = a.standards[sid] ?? 0;
      let style = "background:#dcfce7;color:#14532d;";
      if (rate < 0.5) style = "background:#fee2e2;color:#991b1b;";
      else if (rate < 0.85) style = "background:#fef3c7;color:#92400e;";
      else if (rate < 1.0) style = "background:#ecfccb;color:#365314;";
      html += `<td class="num" style="font-weight:650;${style}">${Math.round(rate * 100)}%</td>`;
    }
    html += `</tr>`;
  }
  html += `</tbody>`;
  document.getElementById("stdHeatmap").innerHTML = html;

  // Per-corner-case comparison across the 3 LLMs
  const llms = [
    DATA.agents.find(a => a.key === "B:openai-deepseek-v4-flash"),
    DATA.agents.find(a => a.key === "B:openai-kimi-k3.1-pro"),
    DATA.agents.find(a => a.key === "B:openai-gpt-6-astra"),
  ].filter(Boolean);
  const allCCs = [...new Set(llms.flatMap(a => Object.keys(a.corner_cases || {})))].sort();

  let ccHtml = `<thead><tr><th>Corner Case</th><th class="right">N</th>`;
  for (const a of llms) {
    ccHtml += `<th class="right">${esc(a.label)} (95% Wilson CI)</th>`;
  }
  ccHtml += `</tr></thead><tbody>`;
  for (const cc of allCCs) {
    const n = llms[0]?.corner_cases?.[cc]?.n ?? 0;
    ccHtml += `<tr><td class="num"><strong>${esc(cc)}</strong></td><td class="right num">${n}</td>`;
    for (const a of llms) {
      const st = a.corner_cases?.[cc];
      if (!st) { ccHtml += `<td class="right num">--</td>`; continue; }
      const cls = st.pass_rate >= 0.85 ? "pass" : (st.pass_rate >= 0.5 ? "warn" : "fail");
      ccHtml += `<td class="right num"><span class="chip ${cls}">${Math.round(st.pass_rate * 100)}%</span> <span style="color:#475569;font-size:11px;">[${Math.round(st.ci_lo * 100)}%, ${Math.round(st.ci_hi * 100)}%]</span></td>`;
    }
    ccHtml += `</tr>`;
  }
  ccHtml += `</tbody>`;
  document.getElementById("ccCompareTable").innerHTML = ccHtml;
}

document.getElementById("metricSwitch").addEventListener("click", e => {
  const btn = e.target.closest("button[data-metric]");
  if (!btn) return;
  state.barMetric = btn.dataset.metric;
  document.querySelectorAll("#metricSwitch button").forEach(b => b.classList.toggle("active", b === btn));
  renderLeaderboard();
});

document.getElementById("pairSwitch").addEventListener("click", e => {
  const btn = e.target.closest("button[data-pair]");
  if (!btn) return;
  state.pairId = btn.dataset.pair;
  renderSignificance();
});

renderLeaderboard();
renderSignificance();
renderSeedMatrix();
renderStandardsAndCCs();
</script>
</body>
</html>
"""


def generate_comparative_html(results_dir: str | Path, out_html: str | Path) -> Path:
    data = build_comparative_data(results_dir)
    html = HTML_TEMPLATE.replace("__COMPARATIVE_JSON__", json.dumps(data))
    out = Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Deal Gauntlet comparative study HTML page.")
    parser.add_argument("--results", default="results_valkyrie", help="Directory with Valkyrie scorecards")
    parser.add_argument("--out", default="results/comparative_study.html", help="Output standalone HTML path")
    args = parser.parse_args(argv)

    out = generate_comparative_html(args.results, args.out)
    print(f"Generated comparative study page: {out} ({out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
