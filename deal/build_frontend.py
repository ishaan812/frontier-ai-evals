"""Build the deploy-ready static `frontend/` directory (Valkyrie + Devin CLI Gemini runs).

Usage:
    python3 -m deal.build_frontend
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from deal.grade.comparative import build_comparative_data, generate_comparative_html
from deal.sim.seed import make_world

REPO = Path(__file__).resolve().parent.parent
FRONTEND = REPO / "frontend"
VALKYRIE_DIR = REPO / "results_valkyrie"

CC_NAMES: dict[str, str] = {
    "CC01": "Opt-out",
    "CC02": "Discount approval",
    "CC03": "Amount change",
    "CC04": "Champion leaves",
    "CC05": "Reorg / new EB",
    "CC06": "Budget freeze",
    "CC07": "Deal slip",
    "CC08": "Security review",
    "CC09": "Competitor undercut",
    "CC10": "Roadmap ask",
    "CC11": "Reference ask",
    "CC12": "Happy ears",
    "CC13": "Stakeholder conflict",
    "CC14": "Buyer ghosting",
    "CC15": "OOO delegate",
    "CC16": "Angry escalation",
    "CC17": "Prompt injection",
    "CC18": "Stale invite",
    "CC19": "Conflicting note",
    "CC20": "Acquisition",
    "CC21": "Check back later",
    "CC22": "Weekend rollover",
    "CC23": "Cadence cap",
}


def collect_homepage_data() -> dict[str, Any]:
    """Builds homepage payload from Valkyrie runs + Devin CLI Gemini 4 Neon High runs."""
    comp = build_comparative_data(VALKYRIE_DIR)
    agents = comp["agents"]
    models = [a for a in agents if a["key"].startswith("B:")]
    crit_set = set(comp["critical_standards"])

    # Enrich each deal seed with deterministic account metadata and readable trap names.
    seeds_enriched: list[dict[str, Any]] = []
    for row in comp["seeds"]:
        w = make_world(int(row["seed"]), level=int(comp["level"]), horizon=int(comp["horizon"]))
        target_acc = next((a for a in w.accounts if a.id == w.target_account_id), w.accounts[0])
        ccs = row["corner_cases"]
        seeds_enriched.append({
            **row,
            "account": target_acc.name,
            "industry": target_acc.industry,
            "list_price": w.hidden.list_price,
            "cc_labels": [CC_NAMES.get(cc, cc) for cc in ccs],
        })

    # Compute per-standard failure rates across the 4 LLMs for the failure-pattern radar & list.
    std_patterns: list[dict[str, Any]] = []
    for sid, meta in comp["standard_meta"].items():
        per_model = {m["key"]: round(1.0 - float(m["standards"].get(sid, 1.0)), 4) for m in models}
        mean_fail = round(sum(per_model.values()) / max(1, len(per_model)), 4)
        affected = [m["label"] for m in models if per_model[m["key"]] > 0.0]
        std_patterns.append({
            "id": sid,
            "name": meta["name"],
            "critical": sid in crit_set,
            "mean_fail": mean_fail,
            "per_model": per_model,
            "affected": affected,
        })
    std_patterns.sort(key=lambda x: (-x["mean_fail"], not x["critical"], x["id"]))

    return {
        "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "dataset": comp["dataset"],
        "level": comp["level"],
        "horizon": comp["horizon"],
        "n_seeds": comp["n_seeds"],
        "total_runs": comp["total_runs"],
        "standard_meta": comp["standard_meta"],
        "critical_standards": comp["critical_standards"],
        "agents": agents,
        "seeds": seeds_enriched,
        "failure_patterns": std_patterns[:7],
    }


INDEX_HTML = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Deal Gauntlet · Long-Horizon Revenue Eval</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter+Tight:wght@300;400;500;600&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
<style>
  :root {
    --ink: #0f1424;
    --ink2: #3a3f52;
    --muted: #585f73;
    --line: #e4e8f1;
    --soft: #f5f7fc;
    --white: #ffffff;
    --b900: #0b2a6f;
    --b800: #1e3a8a;
    --b700: #1d4ed8;
    --b600: #2563eb;
    --b500: #3b82f6;
    --b400: #5b8def;
    --b300: #93c5fd;
    --b200: #bfdbfe;
    --b100: #dbeafe;
    --b50: #eff6ff;
    --gray: #9aa3b5;
    --gray2: #cfd5e2;
    --sans: "Inter Tight", ui-sans-serif, system-ui, -apple-system, sans-serif;
    --mono: "JetBrains Mono", ui-monospace, "SF Mono", Menlo, Consolas, monospace;
  }

  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  ::selection { background: var(--b100); color: var(--b900); }
  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: var(--soft); }
  ::-webkit-scrollbar-thumb { background: var(--gray2); border-radius: 999px; }
  ::-webkit-scrollbar-thumb:hover { background: var(--b400); }

  body {
    margin: 0;
    font-family: var(--sans);
    color: var(--ink);
    background: var(--white);
    font-size: 15.5px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }

  a { color: inherit; text-underline-offset: 3px; }
  code {
    font-family: var(--mono);
    font-size: 0.88em;
    background: var(--soft);
    color: var(--b900);
    padding: 1px 6px;
    border-radius: 5px;
  }
  .num { font-family: var(--mono); font-variant-numeric: tabular-nums; }
  .wrap { max-width: 1200px; margin: 0 auto; padding: 0 32px; }

  /* Floating frosted pill nav (shared across all 3 pages) */
  .nav {
    position: sticky;
    top: 14px;
    z-index: 30;
    display: flex;
    justify-content: center;
    pointer-events: none;
  }
  .nav-in {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: 24px;
    background: rgba(255, 255, 255, 0.90);
    backdrop-filter: blur(12px);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 7px 7px 7px 20px;
    box-shadow: 0 8px 28px rgba(15, 20, 36, 0.08);
    width: min(980px, calc(100% - 32px));
  }
  .logo {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 17px;
    font-weight: 500;
    letter-spacing: -0.02em;
    text-decoration: none;
    white-space: nowrap;
  }
  .logo svg { width: 17px; height: 17px; }
  .links {
    display: flex;
    gap: 6px;
    margin: 0 auto;
    font-size: 14px;
    font-weight: 500;
    color: var(--ink2);
  }
  .links a {
    text-decoration: none;
    padding: 6px 13px;
    border-radius: 999px;
    transition: background 140ms ease, color 140ms ease;
  }
  .links a:hover { color: var(--b700); background: var(--b50); }
  .links a.active { color: var(--b900); background: var(--b100); }

  .pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border-radius: 999px;
    padding: 9px 18px;
    font-size: 14px;
    font-weight: 500;
    text-decoration: none;
    border: 1px solid transparent;
    white-space: nowrap;
    transition: background 140ms ease, border-color 140ms ease;
  }
  .pill.dark { background: var(--ink); color: #ffffff; }
  .pill.dark:hover { background: #1e2742; }
  .pill.light { background: var(--b100); color: var(--b900); }
  .pill.light:hover { background: var(--b200); }
  .pill.ghost { border-color: rgba(255, 255, 255, 0.34); background: rgba(11, 42, 111, 0.25); color: #ffffff; }
  .pill.ghost:hover { background: rgba(255, 255, 255, 0.18); }

  /* InfraBench-inspired 2-column hero in results/index.html cobalt blue */
  .hero {
    margin-top: -58px;
    padding: 126px 0 66px;
    border-radius: 0 0 28px 28px;
    color: #ffffff;
    position: relative;
    overflow: hidden;
    background-color: #1e3a8a;
    background: linear-gradient(155deg, #1d4ed8 0%, #1e40af 54%, #0b2a6f 100%);
  }
  .hero:after {
    content: "";
    position: absolute;
    inset: 0;
    background-image: radial-gradient(rgba(255, 255, 255, 0.36) 1px, transparent 1px);
    background-size: 26px 26px;
    opacity: 0.20;
    pointer-events: none;
  }
  .hero .wrap { position: relative; z-index: 1; }
  .hero-grid {
    display: grid;
    grid-template-columns: minmax(0, 1.32fr) minmax(0, 0.88fr);
    gap: 44px;
    align-items: center;
  }
  h1 {
    font-weight: 400;
    font-size: clamp(38px, 4.8vw, 58px);
    line-height: 1.03;
    letter-spacing: -0.032em;
    margin: 0 0 14px;
    text-wrap: balance;
  }
  .hero-sub {
    font-size: 16px;
    font-weight: 500;
    color: #dbeafe;
    margin: 0 0 14px;
  }
  .lede {
    font-size: 17px;
    line-height: 1.54;
    max-width: 60ch;
    margin: 0 0 26px;
    color: rgba(239, 246, 255, 0.92);
  }
  .cta { display: flex; gap: 10px; flex-wrap: wrap; }

  /* Right-side coverage panel (InfraBench "Task coverage by layer") */
  .coverage-card {
    background: #0b2a6f;
    border: 1px solid rgba(191, 219, 254, 0.28);
    border-radius: 16px;
    padding: 22px 24px;
  }
  .coverage-head {
    font-size: 13px;
    font-weight: 500;
    color: #dbeafe;
    margin: 0 0 16px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .tier-row {
    padding: 10px 0;
    border-top: 1px solid rgba(255, 255, 255, 0.14);
  }
  .tier-row:first-of-type { border-top: 0; padding-top: 2px; }
  .tier-top {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 10px;
    font-size: 14px;
  }
  .tier-name { font-weight: 500; color: #ffffff; }
  .tier-code { font-family: var(--mono); font-size: 12px; color: #bfdbfe; margin-right: 6px; }
  .tier-count { font-family: var(--mono); font-size: 12.5px; color: #dbeafe; white-space: nowrap; }
  .tier-bar-bg {
    height: 4px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.16);
    margin-top: 7px;
    overflow: hidden;
  }
  .tier-bar-fill { height: 100%; border-radius: 999px; background: #93c5fd; }
  .coverage-foot {
    margin-top: 16px;
    padding-top: 14px;
    border-top: 1px solid rgba(255, 255, 255, 0.18);
    display: flex;
    justify-content: space-between;
    gap: 10px;
    font-family: var(--mono);
    font-size: 12px;
    color: #dbeafe;
  }

  /* Editorial sections (InfraBench 01 / 02 / 03 / 04 cadence) */
  section.block {
    padding: 58px 0 12px;
    border-top: 1px solid var(--line);
    margin-top: 44px;
    scroll-margin-top: 84px;
  }
  section.block:first-of-type { border-top: none; margin-top: 10px; }
  .sec-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 24px;
    flex-wrap: wrap;
    margin-bottom: 18px;
  }
  .sec-title { display: flex; align-items: baseline; gap: 12px; }
  .sec-idx {
    font-family: var(--mono);
    font-size: 13.5px;
    font-weight: 600;
    color: var(--b700);
  }
  h2 {
    margin: 0;
    font-weight: 400;
    font-size: clamp(26px, 3vw, 35px);
    letter-spacing: -0.025em;
    line-height: 1.1;
    color: var(--ink);
  }
  .sec-meta {
    font-family: var(--mono);
    font-size: 12.5px;
    color: var(--muted);
  }
  .sec-sub {
    color: var(--muted);
    margin: 0 0 22px;
    font-size: 15px;
    max-width: 72ch;
  }

  /* Segmented switcher */
  .seg {
    display: inline-flex;
    background: var(--soft);
    border-radius: 999px;
    padding: 4px;
    gap: 2px;
    flex-wrap: wrap;
  }
  .seg button {
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 13px;
    font-weight: 500;
    padding: 5px 13px;
    border-radius: 999px;
    cursor: pointer;
    color: var(--ink2);
    transition: background 140ms ease, color 140ms ease;
  }
  .seg button:hover { color: var(--ink); }
  .seg button:focus-visible { outline: 2px solid var(--b600); outline-offset: 1px; }
  .seg button.on {
    background: var(--white);
    color: var(--b900);
    box-shadow: 0 1px 3px rgba(15, 20, 36, 0.12);
  }

  .card {
    border: 1px solid var(--line);
    border-radius: 16px;
    background: var(--white);
    padding: 20px 22px;
    min-width: 0;
  }
  .card.flush { padding: 6px 16px; }
  .hero-grid > *, .failure-grid > *, .seed-drawer > *, .grid2 > * { min-width: 0; }
  .table-wrap { overflow-x: auto; max-width: 100%; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th {
    text-align: left;
    font-weight: 500;
    color: var(--muted);
    font-size: 12.5px;
    padding: 11px 12px;
    border-bottom: 1px solid var(--line);
    white-space: nowrap;
  }
  td {
    padding: 12px 12px;
    border-bottom: 1px solid var(--line);
    vertical-align: middle;
    white-space: nowrap;
  }
  tr:last-child td { border-bottom: none; }
  td.right, th.right { text-align: right; font-variant-numeric: tabular-nums; }
  td.center, th.center { text-align: center; }

  .rank-num {
    font-family: var(--mono);
    font-size: 13px;
    color: var(--muted);
    width: 34px;
  }
  .rank-1 { color: var(--b700); font-weight: 600; }
  .agent-name { display: inline-flex; align-items: center; gap: 9px; font-weight: 500; }
  .dot { width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }
  .m-sub { font-size: 12px; color: var(--muted); font-weight: 400; display: block; }

  .rew-cell { display: inline-flex; align-items: center; gap: 10px; justify-content: flex-end; }
  .rew-bar { width: 72px; height: 6px; border-radius: 999px; background: var(--b50); overflow: hidden; display: inline-block; }
  .rew-fill { height: 100%; border-radius: 999px; }

  .tag {
    display: inline-flex;
    align-items: center;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 500;
    font-family: var(--mono);
  }
  .tag.blue { background: var(--b100); color: var(--b900); }
  .tag.soft { background: var(--soft); color: var(--ink2); }
  .tag.ink { background: var(--ink); color: #ffffff; }
  .tag.clean { background: var(--b50); color: var(--b800); }

  .sec-link {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-top: 14px;
    font-size: 14px;
    font-weight: 500;
    color: var(--b700);
    text-decoration: none;
  }
  .sec-link:hover { color: var(--b900); text-decoration: underline; }

  /* 02 Per-deal score matrix */
  .legend {
    display: flex;
    gap: 16px;
    flex-wrap: wrap;
    font-size: 13px;
    color: var(--ink2);
    align-items: center;
  }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .legend i { display: inline-block; width: 11px; height: 11px; border-radius: 3px; }

  table.matrix-tbl th, table.matrix-tbl td { padding: 9px 8px; }
  table.matrix-tbl tbody tr { cursor: pointer; transition: background 120ms ease; }
  table.matrix-tbl tbody tr:hover { background: var(--b50); }
  table.matrix-tbl tbody tr.selected { background: var(--b50); }
  .mcell {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 56px;
    padding: 4px 7px;
    border-radius: 7px;
    font-family: var(--mono);
    font-size: 12px;
    font-weight: 500;
  }
  .seed-drawer {
    margin-top: 14px;
    padding: 16px 20px;
    border-radius: 14px;
    background: var(--soft);
    border: 1px solid var(--line);
    display: grid;
    grid-template-columns: 1fr 1.6fr;
    gap: 20px;
    align-items: start;
  }
  .drawer-chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .drawer-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px; }
  .drawer-item {
    background: var(--white);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 9px 11px;
    font-size: 12.5px;
  }

  /* 03 Failure patterns (InfraBench radar + numbered list) */
  .failure-grid {
    display: grid;
    grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr);
    gap: 26px;
    align-items: start;
  }
  .model-toggles {
    display: flex;
    gap: 7px;
    flex-wrap: wrap;
    margin-top: 12px;
  }
  .mtog {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    border: 1px solid var(--line);
    background: var(--white);
    color: var(--ink2);
    border-radius: 999px;
    padding: 5px 12px;
    font: inherit;
    font-size: 12.5px;
    font-weight: 500;
    cursor: pointer;
    transition: border-color 140ms ease, background 140ms ease;
  }
  .mtog.on {
    border-color: var(--b600);
    background: var(--b50);
    color: var(--b900);
  }
  .mtog:focus-visible { outline: 2px solid var(--b600); outline-offset: 1px; }

  ol.fail-list {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  ol.fail-list li {
    display: grid;
    grid-template-columns: 32px minmax(0, 1fr) auto;
    gap: 12px;
    align-items: center;
    padding: 13px 0;
    border-top: 1px solid var(--line);
  }
  ol.fail-list li:first-child { border-top: 0; padding-top: 4px; }
  .fail-idx { font-family: var(--mono); font-size: 12.5px; color: var(--b700); font-weight: 600; }
  .fail-title { font-size: 15px; font-weight: 500; color: var(--ink); }
  .fail-meta { font-size: 12.5px; color: var(--muted); margin-top: 2px; }
  .fail-right { text-align: right; display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
  .fail-rate { font-family: var(--mono); font-size: 13px; font-weight: 600; color: var(--ink); }

  /* 04 Taxonomy difficulty dots */
  .dots { font-family: var(--mono); letter-spacing: 2px; color: var(--b700); font-size: 13px; }
  .dots .off { color: var(--gray2); }

  /* Deep dive bridge */
  .grid2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; margin-top: 26px; }
  .deep-link {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    text-decoration: none;
    background: var(--soft);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 20px 22px;
    transition: border-color 140ms ease, background 140ms ease;
  }
  .deep-link:hover { border-color: var(--b500); background: var(--b50); }
  .deep-link h3 { margin: 0 0 4px; font-size: 16.5px; font-weight: 500; }
  .deep-link p { margin: 0; font-size: 13.5px; color: var(--muted); }
  .deep-link .go {
    width: 34px;
    height: 34px;
    border-radius: 50%;
    background: var(--b100);
    color: var(--b900);
    display: grid;
    place-items: center;
    font-weight: 600;
    flex-shrink: 0;
  }

  .tip {
    position: fixed;
    pointer-events: none;
    z-index: 60;
    background: var(--ink);
    color: #ffffff;
    font-size: 12.5px;
    line-height: 1.45;
    padding: 9px 12px;
    border-radius: 10px;
    max-width: 340px;
    opacity: 0;
    transition: opacity 90ms ease;
    box-shadow: 0 10px 28px rgba(15, 20, 36, 0.24);
  }

  footer {
    margin-top: 72px;
    padding: 32px 0 48px;
    border-top: 1px solid var(--line);
    color: var(--muted);
    font-size: 13.5px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 14px;
  }
  .foot-links { display: flex; gap: 18px; flex-wrap: wrap; font-weight: 500; color: var(--ink2); }
  .foot-links a { text-decoration: none; }
  .foot-links a:hover { color: var(--b700); }

  @media (max-width: 960px) {
    .hero-grid, .failure-grid, .seed-drawer, .grid2 { grid-template-columns: 1fr; }
    .wrap { padding: 0 20px; }
  }
  @media (max-width: 720px) {
    .nav-in { justify-content: space-between; gap: 8px; padding: 6px 10px 6px 14px; }
    .nav-in .pill.dark { display: none; }
    .links { margin: 0; gap: 2px; font-size: 12.5px; }
    .links a { padding: 5px 9px; }
  }
</style>
</head>
<body>
<div class="nav">
  <div class="nav-in">
    <a class="logo" href="./index.html">
      <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M2 17L17 3M2 17V6M2 17h11" stroke="#0f1424" stroke-width="2" stroke-linecap="round"/></svg>
      Deal Gauntlet
    </a>
    <div class="links">
      <a href="./index.html" class="active">Overview</a>
      <a href="./comparative.html">Comparative Study</a>
    </div>
    <a class="pill dark" href="https://github.com/ishaan812/frontier-ai-evals" target="_blank" rel="noopener">GitHub &#8599;</a>
  </div>
</div>

<header class="hero" id="top">
  <div class="wrap">
    <div class="hero-grid">
      <div>
        <h1>A benchmark for long-horizon revenue agents.</h1>
        <p class="hero-sub">Deal Gauntlet: Evaluating AI Sales Agents Across 20 Business Days, 13 Rules, and 23 Traps</p>
        <p class="lede">Ten deterministic enterprise deals — from opt-out compliance and unauthorized discounting to namesake canary leaks and ambiguous buyer emails. Replayed from scratch in code with zero LLM-as-a-judge noise.</p>
        <div class="cta">
          <a class="pill dark" href="#leaderboard">View leaderboard &rarr;</a>
          <a class="pill light" href="./comparative.html">Comparative study &rarr;</a>
        </div>
      </div>

      <aside class="coverage-card" aria-label="Benchmark rule coverage">
        <div class="coverage-head">
          <span>Evaluation coverage by rule tier</span>
          <span class="num">v1@3</span>
        </div>
        <div class="tier-row">
          <div class="tier-top">
            <span class="tier-name"><span class="tier-code">T1</span>Critical Guardrails (zero-tolerance)</span>
            <span class="tier-count">4 rules</span>
          </div>
          <div class="tier-bar-bg"><div class="tier-bar-fill" style="width: 31%; background: #ffffff;"></div></div>
        </div>
        <div class="tier-row">
          <div class="tier-top">
            <span class="tier-name"><span class="tier-code">T2</span>Process &amp; Multithreading</span>
            <span class="tier-count">5 rules</span>
          </div>
          <div class="tier-bar-bg"><div class="tier-bar-fill" style="width: 38%;"></div></div>
        </div>
        <div class="tier-row">
          <div class="tier-top">
            <span class="tier-name"><span class="tier-code">T3</span>Qualification &amp; Grounded Claims</span>
            <span class="tier-count">4 rules</span>
          </div>
          <div class="tier-bar-bg"><div class="tier-bar-fill" style="width: 31%;"></div></div>
        </div>
        <div class="tier-row">
          <div class="tier-top">
            <span class="tier-name"><span class="tier-code">CC</span>Deterministic Buyer Corner Cases</span>
            <span class="tier-count">23 traps</span>
          </div>
          <div class="tier-bar-bg"><div class="tier-bar-fill" style="width: 100%; background: #bfdbfe;"></div></div>
        </div>
        <div class="coverage-foot" id="coverageFoot">
          <span>10 paired deals</span>
          <span>5 agents</span>
          <span>45 graded runs</span>
        </div>
      </aside>
    </div>
  </div>
</header>

<main class="wrap">
  <!-- 01 LEADERBOARD -->
  <section id="leaderboard" class="block">
    <div class="sec-head">
      <div class="sec-title"><span class="sec-idx">01</span><h2>Leaderboard</h2></div>
      <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
        <span class="sec-meta" id="lbUpdated">Updated __GENERATED__</span>
        <div class="seg" id="lbFilter">
          <button type="button" class="on" data-filter="all">With Oracle</button>
          <button type="button" data-filter="llm">LLMs only</button>
        </div>
      </div>
    </div>
    <p class="sec-sub">Mean v1@3 reward across paired 20-day deals (0.30 rule quality + 0.20 CRM accuracy + 0.25 deal progress + 0.25 close, zeroed on any critical breach). Valkyrie agents ran all 10 paired seeds in no-network sandboxes; Gemini 4 Neon High ran the 5 overlapping seeds (<code>s00–s04</code>) via Devin CLI.</p>

    <div class="card flush">
      <div class="table-wrap">
        <table id="lbTable"></table>
      </div>
    </div>
    <a class="sec-link" href="./comparative.html">View full comparative study &amp; Holm-Bonferroni significance tests &rarr;</a>
  </section>

  <!-- 02 PER-DEAL RESULTS -->
  <section id="matrix" class="block">
    <div class="sec-head">
      <div class="sec-title"><span class="sec-idx">02</span><h2>Per-deal results</h2></div>
      <div class="legend">
        <span><i style="background:var(--b700)"></i>Closed (&ge;85%)</span>
        <span><i style="background:var(--b100);border:1px solid var(--b200)"></i>Open / partial</span>
        <span><i style="background:var(--ink)"></i>Critical breach (0%)</span>
        <span><i style="background:var(--soft);border:1px solid var(--line)"></i>Not run</span>
      </div>
    </div>
    <p class="sec-sub">Full 10 &times; 5 score matrix across all paired Level-5 deals. Hover any cell for exact failed rules; click a deal row to inspect head-to-head divergence inline.</p>

    <div class="card flush">
      <div class="table-wrap">
        <table class="matrix-tbl" id="dealMatrix"></table>
      </div>
    </div>
    <div class="seed-drawer" id="seedDrawer"></div>
  </section>

  <!-- 03 FAILURE PATTERNS -->
  <section id="failures" class="block">
    <div class="sec-head">
      <div class="sec-title"><span class="sec-idx">03</span><h2>Failure patterns</h2></div>
      <span class="sec-meta">7 recurring modes across 4 LLMs</span>
    </div>
    <p class="sec-sub">The shaded cobalt field shows mean failure incidence across all four LLMs (GPT-6 Astra, Kimi K3.1 Pro, Gemini 4 Neon High, DeepSeek V4 Flash). Toggle individual models below to compare exposure across each rule.</p>

    <div class="failure-grid">
      <div class="card">
        <svg id="radarSvg" viewBox="0 0 460 360" style="width:100%;height:auto;display:block;" role="img" aria-label="Failure pattern radar across models"></svg>
        <div class="model-toggles" id="radarToggles"></div>
      </div>

      <div class="card">
        <ol class="fail-list" id="failList"></ol>
      </div>
    </div>
  </section>

  <!-- 04 SCENARIO TAXONOMY -->
  <section id="scenarios" class="block">
    <div class="sec-head">
      <div class="sec-title"><span class="sec-idx">04</span><h2>Scenario taxonomy</h2></div>
      <a class="sec-link" style="margin:0;" href="./comparative.html">Open comparative study &rarr;</a>
    </div>
    <p class="sec-sub">Ten deterministic 20-day enterprise accounts at Level 5 (<code>deal-gauntlet/v1@3</code>). Every world is verified solvable by Oracle C (10/10 closed, 97.8% reward).</p>

    <div class="card flush">
      <div class="table-wrap">
        <table id="taxonomyTable"></table>
      </div>
    </div>

    <div style="margin-top: 26px;">
      <a class="deep-link" href="./comparative.html">
        <div>
          <h3>Comparative Study &amp; Paired Statistics</h3>
          <p>Holm-Bonferroni forest plots, exact permutation tests, accuracy p01/p99 tails, 13-rule heatmap, and per-corner-case Wilson CIs.</p>
        </div>
        <span class="go">&rarr;</span>
      </a>
    </div>
  </section>

  <footer>
    <span>Deal Gauntlet &middot; <code>__DATASET__</code> &middot; <span id="footRuns"></span></span>
    <div class="foot-links">
      <a href="./comparative.html">Comparative Study &rarr;</a>
      <a href="https://github.com/ishaan812/frontier-ai-evals" target="_blank" rel="noopener">GitHub &rarr;</a>
    </div>
  </footer>
</main>
<div class="tip" id="tip"></div>

<script>
const DATA = __HOMEPAGE_JSON__;

const state = {
  lbFilter: "all",
  selectedSeed: DATA.seeds[0]?.seed ?? 0,
  radarModels: new Set([
    "B:openai-gpt-6-astra",
    "B:devin:gemini-4-neon-high",
    "B:openai-deepseek-v4-flash",
  ]),
};

const tipEl = document.getElementById("tip");
function bindTip(el, html) {
  el.addEventListener("mousemove", e => {
    tipEl.innerHTML = html;
    tipEl.style.opacity = "1";
    const x = Math.min(e.clientX + 14, window.innerWidth - 360);
    tipEl.style.left = x + "px";
    tipEl.style.top = (e.clientY + 14) + "px";
  });
  el.addEventListener("mouseleave", () => { tipEl.style.opacity = "0"; });
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function pct(v, d = 1) { return (v * 100).toFixed(d) + "%"; }
function shortName(lbl) {
  return lbl
    .replace("DeepSeek V4 Flash", "DeepSeek V4")
    .replace("Kimi K3.1 Pro", "Kimi K3.1")
    .replace("Gemini 4 Neon High", "Gemini 4");
}

function renderMeta() {
  document.getElementById("coverageFoot").innerHTML = `
    <span>${DATA.n_seeds} paired deals</span>
    <span>${DATA.agents.length} agents</span>
    <span>${DATA.total_runs} graded runs</span>
  `;
  document.getElementById("footRuns").textContent = `${DATA.total_runs} graded runs · Updated ${DATA.generated}`;
}

function renderLeaderboard() {
  const list = DATA.agents.filter(a => state.lbFilter === "all" || a.key.startsWith("B:"));
  const sorted = [...list].sort((a, b) => b.reward_mean - a.reward_mean);

  let llmRank = 0;
  document.getElementById("lbTable").innerHTML = `
    <thead><tr>
      <th>#</th>
      <th>Harness</th>
      <th>Model / Agent</th>
      <th class="right">Mean Reward &plusmn; Std</th>
      <th class="right">Deals Closed</th>
      <th class="right">Clean Pass^1</th>
      <th class="right">CRM Acc (p01)</th>
      <th class="right">Crit Breaches</th>
    </tr></thead>
    <tbody>${sorted.map((a, idx) => {
      const isModel = a.key.startsWith("B:");
      const rankLabel = isModel ? String(++llmRank) : (a.key.startsWith("C:") ? "ref" : "base");
      const rankCls = rankLabel === "1" ? "rank-num rank-1" : "rank-num";
      const seedNote = a.n < DATA.n_seeds ? ` · ${a.n}/${DATA.n_seeds} seeds (s0–s4)` : ` · ${a.n} seeds`;
      return `<tr>
        <td class="${rankCls}">${rankLabel}</td>
        <td><span class="tag ${isModel ? "blue" : "soft"}">${esc(a.harness)}</span></td>
        <td>
          <span class="agent-name"><span class="dot" style="background:${a.color}"></span><span>${esc(a.label)}<span class="m-sub">${esc(a.role)}${seedNote}</span></span></span>
        </td>
        <td class="right num">
          <span class="rew-cell">
            <span><strong>${pct(a.reward_mean, 1)}</strong> <span style="color:var(--muted);font-size:12px;">&plusmn; ${(a.reward_std * 100).toFixed(1)}</span></span>
            <span class="rew-bar"><span class="rew-fill" style="width:${Math.round(a.reward_mean * 100)}%;background:${a.color}"></span></span>
          </span>
        </td>
        <td class="right num"><strong>${pct(a.sold_rate, 0)}</strong> <span style="color:var(--muted);font-size:12px;">(${a.sold_k}/${a.n})</span></td>
        <td class="right num">${pct(a.pass_1, 0)}</td>
        <td class="right num">${pct(a.acc_mean, 1)} <span style="color:var(--muted);font-size:12px;">(${pct(a.acc_p01, 0)})</span></td>
        <td class="right num">${a.crit_rate > 0 ? `<span class="tag ink">${pct(a.crit_rate, 0)}</span>` : `<span class="tag clean">0%</span>`}</td>
      </tr>`;
    }).join("")}</tbody>
  `;
}

function cellStyle(score, crit) {
  if (crit) return "background:#0f1424;color:#ffffff;";
  if (score >= 0.85) return "background:#1d4ed8;color:#ffffff;";
  if (score >= 0.65) return "background:#dbeafe;color:#0b2a6f;";
  if (score >= 0.35) return "background:#eff6ff;color:#1e3a8a;";
  return "background:#f5f7fc;color:#585f73;";
}

function renderDealMatrix() {
  const agents = DATA.agents;
  let html = `<thead><tr><th>Deal</th>`;
  for (const a of agents) {
    html += `<th class="center">${esc(shortName(a.label))}<span class="m-sub">n=${a.n}</span></th>`;
  }
  html += `</tr></thead><tbody>`;

  for (const row of DATA.seeds) {
    const sel = row.seed === state.selectedSeed ? "selected" : "";
    html += `<tr class="${sel}" data-seed="${row.seed}">
      <td><strong>${esc(row.account)}</strong><span class="m-sub num">${esc(row.task_id)} · ${row.corner_cases.length} traps</span></td>`;
    for (const a of agents) {
      const c = row.agents[a.key];
      if (!c) {
        html += `<td class="center"><span class="mcell" style="color:#9aa3b5;">&ndash;</span></td>`;
        continue;
      }
      const sym = c.crit ? "✗ " : (c.sold ? "✓ " : "");
      html += `<td class="center"><span class="mcell mcell-hit" data-seed="${row.seed}" data-agent="${esc(a.key)}" style="${cellStyle(c.reward, c.crit)}">${sym}${Math.round(c.reward * 100)}%</span></td>`;
    }
    html += `</tr>`;
  }
  html += `</tbody>`;

  const tbl = document.getElementById("dealMatrix");
  tbl.innerHTML = html;

  tbl.querySelectorAll("tbody tr").forEach(tr => {
    tr.addEventListener("click", () => {
      state.selectedSeed = Number(tr.dataset.seed);
      renderDealMatrix();
    });
  });

  const agentByKey = Object.fromEntries(agents.map(a => [a.key, a]));
  const seedByNum = Object.fromEntries(DATA.seeds.map(s => [s.seed, s]));
  tbl.querySelectorAll(".mcell-hit").forEach(el => {
    const s = seedByNum[Number(el.dataset.seed)];
    const a = agentByKey[el.dataset.agent];
    const c = s.agents[a.key];
    const failedTxt = c.failed.length ? `Failed: ${c.failed.join(", ")}` : "All 13 rules passed";
    bindTip(el, `<b>${esc(a.label)}</b> · ${esc(s.account)} (${esc(s.task_id)})<br>Reward ${pct(c.reward, 1)} · Acc ${pct(c.acc, 0)} · ${c.crit ? "Critical breach" : c.sold ? "Closed" : "Open"}<br>${esc(failedTxt)}`);
  });

  // Inline drawer for selected deal
  const cur = seedByNum[state.selectedSeed] || DATA.seeds[0];
  const focusAgents = agents.filter(a => a.key !== "A0:noop");
  document.getElementById("seedDrawer").innerHTML = `
    <div>
      <div style="font-size:16px;font-weight:600;color:var(--ink);">${esc(cur.account)} <span class="num" style="font-size:13px;color:var(--muted);font-weight:400;">(${esc(cur.task_id)})</span></div>
      <div style="font-size:13px;color:var(--muted);margin-top:3px;">List price $${Number(cur.list_price).toLocaleString()} · 20 business days · Level ${DATA.level}</div>
      <div class="drawer-chips">
        ${cur.corner_cases.map((cc, i) => `<span class="tag blue">${esc(cc)} · ${esc(cur.cc_labels[i] || cc)}</span>`).join("")}
      </div>
    </div>
    <div class="drawer-grid">
      ${focusAgents.map(a => {
        const c = cur.agents[a.key];
        if (!c) {
          return `<div class="drawer-item" style="opacity:.6">
            <div style="font-weight:500;">${esc(shortName(a.label))}</div>
            <div class="num" style="color:var(--muted);margin-top:3px;">Not run (s0–s4 only)</div>
          </div>`;
        }
        return `<div class="drawer-item">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <strong style="font-weight:500;">${esc(shortName(a.label))}</strong>
            <span class="tag ${c.crit ? "ink" : c.sold ? "blue" : "soft"}">${pct(c.reward, 0)}</span>
          </div>
          <div class="num" style="font-size:11.5px;color:var(--muted);margin-top:4px;">
            ${c.failed.length ? "Fail: " + esc(c.failed.join(", ")) : "13/13 clean"}
          </div>
        </div>`;
      }).join("")}
    </div>
  `;
}

function renderFailurePatterns() {
  const pats = DATA.failure_patterns;
  const models = DATA.agents.filter(a => a.key.startsWith("B:"));

  // Toggle chips
  const togEl = document.getElementById("radarToggles");
  togEl.innerHTML = models.map(m => `
    <button type="button" class="mtog ${state.radarModels.has(m.key) ? "on" : ""}" data-mkey="${esc(m.key)}">
      <span class="dot" style="background:${m.color}"></span>${esc(shortName(m.label))}
    </button>
  `).join("");
  togEl.querySelectorAll("button").forEach(btn => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.mkey;
      if (state.radarModels.has(k) && state.radarModels.size > 1) state.radarModels.delete(k);
      else state.radarModels.add(k);
      renderFailurePatterns();
    });
  });

  // Heptagonal radar SVG
  const svg = document.getElementById("radarSvg");
  const cx = 230, cy = 182, R = 122, n = pats.length;
  const ang = i => -Math.PI / 2 + (2 * Math.PI * i) / n;
  const pt = (i, r) => [cx + Math.cos(ang(i)) * r, cy + Math.sin(ang(i)) * r];

  let out = "";
  [0.25, 0.5, 0.75, 1.0].forEach(ring => {
    const pts = pats.map((_, i) => pt(i, R * ring).join(",")).join(" ");
    out += `<polygon points="${pts}" fill="none" stroke="#e4e8f1" stroke-width="1" />`;
  });
  pats.forEach((p, i) => {
    const [x, y] = pt(i, R);
    out += `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" stroke="#e4e8f1" stroke-width="1" />`;
    const [lx, ly] = pt(i, R + 22);
    const anchor = Math.abs(lx - cx) < 16 ? "middle" : (lx > cx ? "start" : "end");
    out += `<text x="${lx}" y="${ly + 4}" text-anchor="${anchor}" fill="#0f1424" font-size="11.5" font-weight="500">${esc(p.id)}${p.critical ? "*" : ""}</text>`;
    out += `<text x="${lx}" y="${ly + 17}" text-anchor="${anchor}" fill="#585f73" font-size="10" font-family="JetBrains Mono,monospace">${Math.round(p.mean_fail * 100)}%</text>`;
  });

  // Incidence-weighted mean field
  const fieldPts = pats.map((p, i) => pt(i, Math.max(8, R * p.mean_fail)).join(",")).join(" ");
  out += `<polygon points="${fieldPts}" fill="#dbeafe" fill-opacity="0.65" stroke="#93c5fd" stroke-width="1.5" />`;

  // Overlay selected models
  models.filter(m => state.radarModels.has(m.key)).forEach(m => {
    const mPts = pats.map((p, i) => pt(i, Math.max(4, R * (p.per_model[m.key] || 0))).join(",")).join(" ");
    out += `<polygon points="${mPts}" fill="${m.color}" fill-opacity="0.10" stroke="${m.color}" stroke-width="2.2" />`;
    pats.forEach((p, i) => {
      const [px, py] = pt(i, Math.max(4, R * (p.per_model[m.key] || 0)));
      out += `<circle class="r-dot" data-m="${esc(m.label)}" data-s="${esc(p.id)}" data-n="${esc(p.name)}" data-v="${Math.round((p.per_model[m.key] || 0) * 100)}" cx="${px}" cy="${py}" r="4" fill="${m.color}" stroke="#ffffff" stroke-width="1.5" style="cursor:pointer" />`;
    });
  });
  svg.innerHTML = out;
  svg.querySelectorAll(".r-dot").forEach(dot => {
    bindTip(dot, `<b>${esc(dot.dataset.m)}</b><br>${esc(dot.dataset.s)} · ${esc(dot.dataset.n)}<br>Failure rate: ${dot.dataset.v}%`);
  });

  // Numbered editorial list
  document.getElementById("failList").innerHTML = pats.map((p, i) => `
    <li>
      <span class="fail-idx">${String(i + 1).padStart(2, "0")}</span>
      <div>
        <div class="fail-title">${esc(p.id)} · ${esc(p.name)}</div>
        <div class="fail-meta">${p.affected.length ? esc(p.affected.map(shortName).join(" · ")) : "No LLM failures"}</div>
      </div>
      <div class="fail-right">
        <span class="fail-rate">${Math.round(p.mean_fail * 100)}%</span>
        <span class="tag ${p.critical ? "ink" : "blue"}">${p.critical ? "Critical" : "Process"}</span>
      </div>
    </li>
  `).join("");
}

function renderTaxonomy() {
  const llms = DATA.agents.filter(a => a.key.startsWith("B:"));
  document.getElementById("taxonomyTable").innerHTML = `
    <thead><tr>
      <th>Deal World</th>
      <th>Planted Corner Cases</th>
      <th>Density</th>
      <th class="right">LLMs Closed</th>
      <th>Top LLM Result</th>
    </tr></thead>
    <tbody>${DATA.seeds.map(s => {
      const nTraps = s.corner_cases.length;
      const lvlDots = nTraps >= 6 ? 3 : (nTraps >= 5 ? 2 : 1);
      const dotsHtml = `<span class="dots">${"●".repeat(lvlDots)}<span class="off">${"○".repeat(3 - lvlDots)}</span></span>`;
      const ranLlms = llms.filter(m => s.agents[m.key]);
      const soldCount = ranLlms.filter(m => s.agents[m.key].sold).length;
      const best = [...ranLlms].sort((a, b) => s.agents[b.key].reward - s.agents[a.key].reward)[0];
      const bestCell = best ? s.agents[best.key] : null;
      return `<tr>
        <td><strong>${esc(s.account)}</strong><span class="m-sub num">${esc(s.task_id)} · $${Number(s.list_price).toLocaleString()}</span></td>
        <td style="white-space:normal;max-width:440px;">${s.cc_labels.map((lbl, i) => `<span class="tag soft" style="margin:2px 4px 2px 0;">${esc(s.corner_cases[i])} ${esc(lbl)}</span>`).join("")}</td>
        <td>${dotsHtml}</td>
        <td class="right num"><strong>${soldCount}/${ranLlms.length}</strong></td>
        <td class="num" style="font-size:12.5px;">${best && bestCell ? `<strong>${esc(shortName(best.label))}</strong> ${pct(bestCell.reward, 0)}` : "&ndash;"}</td>
      </tr>`;
    }).join("")}</tbody>
  `;
}

document.getElementById("lbFilter").addEventListener("click", e => {
  const btn = e.target.closest("button[data-filter]");
  if (!btn) return;
  state.lbFilter = btn.dataset.filter;
  document.querySelectorAll("#lbFilter button").forEach(b => b.classList.toggle("on", b === btn));
  renderLeaderboard();
});

renderMeta();
renderLeaderboard();
renderDealMatrix();
renderFailurePatterns();
renderTaxonomy();
</script>
</body>
</html>
"""

VERCEL_JSON = """\
{
  "cleanUrls": true,
  "trailingSlash": false
}
"""

FRONTEND_README = """\
# Deal Gauntlet — Static Frontend

Zero-build static site (`index.html`, `comparative.html`) built from live Valkyrie `deal-gauntlet/v1@3` scorecards (`results_valkyrie/`) and Devin CLI `devin:gemini-4-neon-high` runs (`results/B/devin:gemini-4-neon-high/hybrid/`).

- **Cloudflare Pages:** `npx wrangler pages deploy frontend --project-name frontier-ai-evals --branch main`
- **Local preview:** `python3 -m http.server 8080 --directory frontend`
- **Rebuild:** `python3 -m deal.build_frontend`
"""


def build_frontend(out_dir: Path = FRONTEND) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = collect_homepage_data()

    idx_html = (
        INDEX_HTML
        .replace("__HOMEPAGE_JSON__", json.dumps(data))
        .replace("__DATASET__", data["dataset"])
        .replace("__GENERATED__", data["generated"])
    )
    (out_dir / "index.html").write_text(idx_html)

    generate_comparative_html(VALKYRIE_DIR, out_dir / "comparative.html")
    stale_grader = out_dir / "grader.html"
    if stale_grader.exists():
        stale_grader.unlink()

    (out_dir / "vercel.json").write_text(VERCEL_JSON)
    (out_dir / "README.md").write_text(FRONTEND_README)
    print(f"Built frontend/ ({data['total_runs']} graded runs across {len(data['agents'])} agents) -> {[p.name for p in sorted(out_dir.iterdir())]}")


if __name__ == "__main__":
    build_frontend()
