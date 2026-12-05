"""Generate a standalone interactive HTML comparative study from Valkyrie + Devin CLI scorecards.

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

MODELS_ORDER: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("C:oracle-c", "Oracle C", "Solvability ceiling", "#0b2a6f", "0363c41c-b4b7-43b4-bad9-cd979d838f9a", "Valkyrie · oracle"),
    ("B:openai-gpt-6-astra", "GPT-6 Astra", "Frontier LLM", "#1d4ed8", "4f944a98-b1f4-4def-b3da-03a34040b55a", "Valkyrie · terminus2"),
    ("B:openai-kimi-k3.1-pro", "Kimi K3.1 Pro", "Mid-tier LLM", "#3b82f6", "2392b419 / 63407c3d", "Valkyrie · terminus2"),
    ("B:devin:gemini-4-neon-high", "Gemini 4 Neon High", "Devin CLI (5 seeds)", "#0284c7", "devin-cli · s0–s4", "Devin CLI · hybrid"),
    ("B:openai-deepseek-v4-flash", "DeepSeek V4 Flash", "Fast / small LLM", "#60a5fa", "5ae1cb1d / 0501feca", "Valkyrie · terminus2"),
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


def _compute_reward(card: dict[str, Any]) -> float:
    if "valkyrie_reward" in card and card["valkyrie_reward"] is not None:
        return round(float(card["valkyrie_reward"]), 4)
    if card.get("critical_fail"):
        return 0.0
    q = float(card.get("quality", 0.0))
    acc = float((card.get("accuracy") or {}).get("composite", 0.0))
    ds = float((card.get("outcomes") or {}).get("deal_score", 0.0))
    sold = 1.0 if (card.get("outcomes") or {}).get("sold") else 0.0
    return round(0.30 * q + 0.20 * acc + 0.25 * ds + 0.25 * sold, 4)


def _default_extra_dirs(results_dir: str | Path) -> list[Path]:
    repo_root = Path(results_dir).resolve().parent
    gemini_dir = repo_root / "results" / "B" / "devin:gemini-4-neon-high" / "hybrid"
    return [gemini_dir] if gemini_dir.exists() else []


def build_comparative_data(
    results_dir: str | Path,
    extra_dirs: list[str | Path] | None = None,
) -> dict[str, Any]:
    raw_cards = load_scorecards(results_dir)
    for d in (_default_extra_dirs(results_dir) if extra_dirs is None else [Path(p) for p in extra_dirs]):
        raw_cards.extend(load_scorecards(d))

    # Deduplicate by (arm, model, seed, repeat) and backfill v1@3 reward for non-Valkyrie runs.
    seen: set[tuple[str, str, int, int]] = set()
    cards: list[dict[str, Any]] = []
    for c in raw_cards:
        k = (str(c.get("arm", "")), str(c.get("model", "")), int(c["seed"]), int(c.get("repeat", 0)))
        if k in seen:
            continue
        seen.add(k)
        c_copy = dict(c)
        c_copy["valkyrie_reward"] = _compute_reward(c_copy)
        cards.append(c_copy)

    groups: dict[str, list[dict[str, Any]]] = {}
    for c in cards:
        groups.setdefault(f"{c['arm']}:{c['model']}", []).append(c)

    agents: list[dict[str, Any]] = []
    for key, label, role, color, run_id, harness in MODELS_ORDER:
        cs = sorted(groups.get(key, []), key=lambda x: int(x["seed"]))
        if not cs:
            continue
        ast = accuracy_stats(cs)
        comp = ast["accuracy.composite"]
        rew_arr = np.array([float(c["valkyrie_reward"]) for c in cs], dtype=np.float64)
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
            "harness": harness,
            "color": color,
            "run_id": run_id,
            "n": len(cs),
            "seeds": [int(c["seed"]) for c in cs],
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
            "sold_k": int(np.sum(sold_arr)),
            "crit_rate": round(float(np.mean(crit_arr)), 4),
            "pass_1": pass_hat_k(cs, 1),
            "standards": std_rates,
            "corner_cases": by_corner_case(cs),
        })

    pair_specs = [
        ("astra_vs_kimi", "GPT-6 Astra vs Kimi K3.1 Pro", "B:openai-gpt-6-astra", "B:openai-kimi-k3.1-pro"),
        ("astra_vs_gemini", "GPT-6 Astra vs Gemini 4 Neon High", "B:openai-gpt-6-astra", "B:devin:gemini-4-neon-high"),
        ("astra_vs_deepseek", "GPT-6 Astra vs DeepSeek V4 Flash", "B:openai-gpt-6-astra", "B:openai-deepseek-v4-flash"),
        ("kimi_vs_gemini", "Kimi K3.1 Pro vs Gemini 4 Neon High", "B:openai-kimi-k3.1-pro", "B:devin:gemini-4-neon-high"),
        ("kimi_vs_deepseek", "Kimi K3.1 Pro vs DeepSeek V4 Flash", "B:openai-kimi-k3.1-pro", "B:openai-deepseek-v4-flash"),
        ("gemini_vs_deepseek", "Gemini 4 Neon High vs DeepSeek V4 Flash", "B:devin:gemini-4-neon-high", "B:openai-deepseek-v4-flash"),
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
            "n_paired": rows[0]["n_seeds"] if rows else 0,
            "rows": rows,
            "mcnemar_sold": mcnemar(groups[k1], groups[k2], "outcomes.sold"),
            "mcnemar_crit": mcnemar(groups[k1], groups[k2], "critical_fail"),
        }

    all_seeds = sorted({int(c["seed"]) for c in cards})
    seeds_data: list[dict[str, Any]] = []
    for s in all_seeds:
        by_agent: dict[str, dict[str, Any]] = {}
        ccs: list[str] = []
        for key, _, _, _, _, _ in MODELS_ORDER:
            match = next((c for c in groups.get(key, []) if int(c["seed"]) == s), None)
            if match:
                if not ccs and key.startswith(("C:", "B:openai")):
                    ccs = list(match.get("corner_cases") or [])
                failed = sorted(sid for sid, info in match["standards"].items() if not info["pass"])
                violations = {
                    sid: (info.get("violations") or [""])[0][:160]
                    for sid, info in match["standards"].items()
                    if not info["pass"]
                }
                by_agent[key] = {
                    "reward": round(float(match["valkyrie_reward"]), 4),
                    "quality": round(float(match["quality"]), 4),
                    "acc": round(float(match["accuracy"]["composite"]), 4),
                    "meddpicc": round(float(match["accuracy"]["meddpicc_accuracy"]), 4),
                    "deal_score": round(float(match["outcomes"]["deal_score"]), 4),
                    "sold": bool(match["outcomes"]["sold"]),
                    "crit": bool(match["critical_fail"]),
                    "failed": failed,
                    "violations": violations,
                }
        if not ccs:
            first_match = next((c for c in cards if int(c["seed"]) == s), None)
            ccs = list((first_match or {}).get("corner_cases") or [])
        seeds_data.append({"seed": s, "task_id": f"deal-l5-s{s:02d}", "corner_cases": ccs, "agents": by_agent})

    return {
        "dataset": "deal-gauntlet/v1@3",
        "level": 5,
        "horizon": 20,
        "n_seeds": len(all_seeds),
        "total_runs": sum(a["n"] for a in agents),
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
<title>Deal Gauntlet · Comparative Study</title>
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
    --crit-bg: #fff1f2;
    --crit-ink: #9f1239;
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
    padding: 8px 16px;
    font-size: 13.5px;
    font-weight: 500;
    text-decoration: none;
    border: 1px solid transparent;
    white-space: nowrap;
    transition: background 140ms ease, border-color 140ms ease;
  }
  .pill.dark { background: var(--ink); color: #ffffff; }
  .pill.dark:hover { background: #1e2742; }
  .pill.ghost { border-color: rgba(255, 255, 255, 0.30); background: rgba(255, 255, 255, 0.12); color: #ffffff; }
  .pill.ghost:hover { background: rgba(255, 255, 255, 0.22); }

  /* Compact cobalt hero */
  .hero {
    margin-top: -58px;
    padding: 112px 0 44px;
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
  .hero-row {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 28px;
    flex-wrap: wrap;
  }
  .hero h1 {
    font-weight: 400;
    font-size: clamp(34px, 4.2vw, 50px);
    line-height: 1.05;
    letter-spacing: -0.03em;
    margin: 0 0 12px;
  }
  .hero p {
    margin: 0;
    font-size: 16.5px;
    line-height: 1.5;
    max-width: 68ch;
    color: rgba(239, 246, 255, 0.92);
  }
  .hero code { background: rgba(255, 255, 255, 0.16); color: #ffffff; }
  .hero-anchors {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    margin-top: 22px;
  }
  .hero-anchors a {
    font-size: 13px;
    font-weight: 500;
    text-decoration: none;
    color: rgba(255, 255, 255, 0.94);
    padding: 6px 13px;
    border-radius: 999px;
    border: 1px solid rgba(255, 255, 255, 0.26);
    background: rgba(11, 42, 111, 0.26);
    transition: background 140ms ease;
  }
  .hero-anchors a:hover { background: rgba(255, 255, 255, 0.18); }

  /* KPI strip (editorial top-rule, matching results/index.html) */
  .kpis {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 24px;
    padding: 36px 0 10px;
  }
  .kpi { border-top: 1px solid var(--line); padding-top: 14px; }
  .kpi:first-child { border-top: 2px solid var(--b700); }
  .kpi .k { font-size: 13.5px; color: var(--ink2); font-weight: 500; }
  .kpi .v {
    font-size: 32px;
    font-weight: 400;
    letter-spacing: -0.03em;
    line-height: 1.14;
    margin: 6px 0 4px;
    font-variant-numeric: tabular-nums;
    color: var(--ink);
  }
  .kpi .d { font-size: 13px; color: var(--muted); line-height: 1.4; }

  /* Sections */
  section.block {
    padding: 52px 0 12px;
    border-top: 1px solid var(--line);
    margin-top: 38px;
    scroll-margin-top: 84px;
  }
  section.block:first-of-type { border-top: none; margin-top: 16px; }
  .sec-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 24px;
    flex-wrap: wrap;
    margin-bottom: 22px;
  }
  .sec-title {
    display: flex;
    align-items: baseline;
    gap: 12px;
  }
  .sec-idx {
    font-family: var(--mono);
    font-size: 13px;
    font-weight: 600;
    color: var(--b700);
  }
  h2 {
    margin: 0;
    font-weight: 400;
    font-size: clamp(26px, 2.8vw, 34px);
    letter-spacing: -0.025em;
    line-height: 1.12;
    color: var(--ink);
  }
  .sec-sub {
    margin: 8px 0 0;
    font-size: 15px;
    color: var(--muted);
    max-width: 72ch;
  }

  /* Segmented switchers */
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
    padding: 6px 13px;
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

  /* Clean hairline cards (16px radius, border only) */
  .card {
    border: 1px solid var(--line);
    border-radius: 16px;
    background: var(--white);
    padding: 22px 24px;
    min-width: 0;
  }
  .card.soft {
    background: var(--soft);
    border-color: var(--line);
  }
  .grid2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; }
  .grid2 > *, .seed-split > * { min-width: 0; }
  .table-wrap { overflow-x: auto; max-width: 100%; }

  .chart-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    margin-bottom: 10px;
    flex-wrap: wrap;
  }
  .chart-head .t { font-size: 15.5px; font-weight: 500; color: var(--ink); }
  .chart-head .s { font-size: 12.5px; color: var(--muted); }
  svg.chart { width: 100%; height: auto; display: block; }
  svg text { font-family: var(--sans); }

  /* Tables */
  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
  th {
    text-align: left;
    font-weight: 500;
    color: var(--muted);
    font-size: 12.5px;
    padding: 10px 12px;
    border-bottom: 1px solid var(--line);
    white-space: nowrap;
  }
  td {
    padding: 11px 12px;
    border-bottom: 1px solid var(--line);
    vertical-align: middle;
    white-space: nowrap;
  }
  tr:last-child td { border-bottom: none; }
  td.right, th.right { text-align: right; font-variant-numeric: tabular-nums; }
  td.center, th.center { text-align: center; }

  .agent-cell { display: inline-flex; align-items: center; gap: 9px; font-weight: 500; }
  .dot { width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }
  .sub-meta { display: block; font-size: 12px; font-weight: 400; color: var(--muted); }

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
  .tag.crit { background: var(--crit-bg); color: var(--crit-ink); }
  .tag.clean { background: var(--b50); color: var(--b800); }

  /* Seed matrix + inspector */
  .seed-split {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 360px;
    gap: 20px;
    align-items: start;
  }
  table.seed-matrix th, table.seed-matrix td {
    padding: 9px 8px;
    border-bottom: 1px solid var(--line);
  }
  table.seed-matrix tbody tr { cursor: pointer; transition: background 120ms ease; }
  table.seed-matrix tbody tr:hover td:first-child,
  table.seed-matrix tbody tr.selected td:first-child { color: var(--b700); }
  table.seed-matrix tbody tr.selected { background: var(--b50); }
  table.seed-matrix td.cell-score {
    text-align: center;
    font-family: var(--mono);
    font-size: 12px;
    font-weight: 500;
    border-radius: 6px;
  }
  .score-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 58px;
    padding: 4px 7px;
    border-radius: 8px;
    font-family: var(--mono);
    font-size: 12px;
    font-weight: 500;
  }

  .inspector {
    background: var(--soft);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 18px 20px;
    position: sticky;
    top: 84px;
  }
  .inspector h3 { margin: 0 0 6px; font-size: 16px; font-weight: 600; letter-spacing: -0.01em; }
  .seed-model-row {
    background: var(--white);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 11px 13px;
    margin-top: 9px;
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
    color: var(--muted);
    font-family: var(--mono);
  }

  /* 13-standard blue-monochrome heatmap */
  table.std-heat th, table.std-heat td {
    border-bottom: 1px solid var(--line);
    padding: 8px 8px;
    text-align: center;
  }
  table.std-heat td.std-label, table.std-heat th.std-label { text-align: left; padding-left: 12px; }
  .heat-cell {
    display: inline-block;
    min-width: 50px;
    padding: 4px 6px;
    border-radius: 7px;
    font-family: var(--mono);
    font-size: 12px;
    font-weight: 500;
  }

  .prose { max-width: 74ch; color: var(--ink2); font-size: 14.5px; }
  .prose ul { padding-left: 18px; margin: 0; }
  .prose li { margin-bottom: 10px; line-height: 1.55; }
  .prose strong { color: var(--ink); font-weight: 600; }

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
    flex-wrap: wrap;
    gap: 12px;
  }

  @media (max-width: 980px) {
    .kpis { grid-template-columns: 1fr 1fr; }
    .grid2, .seed-split { grid-template-columns: 1fr; }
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
      <a href="./index.html">Overview</a>
      <a href="./comparative.html" class="active">Comparative Study</a>
    </div>
    <a class="pill dark" href="https://github.com/ishaan812/frontier-ai-evals" target="_blank" rel="noopener">GitHub &#8599;</a>
  </div>
</div>

<header class="hero">
  <div class="wrap">
    <div class="hero-row">
      <div>
        <h1>Comparative Study</h1>
        <p id="heroDesc">Paired statistical evaluation across <code>deal-gauntlet/v1@3</code> (40 live Vals AI Valkyrie runs across 10 paired 20-day deals + 5 overlapping Devin CLI runs for Gemini 4 Neon High).</p>
      </div>
    </div>
    <div class="hero-anchors">
      <a href="#leaderboard">Leaderboard</a>
      <a href="#significance">Paired Significance</a>
      <a href="#seeds">Seed-by-Seed</a>
      <a href="#standards">13 Rules &amp; Corner Cases</a>
      <a href="#methodology">Provenance</a>
    </div>
  </div>
</header>

<main class="wrap">
  <div class="kpis" id="kpiStrip"></div>

  <!-- LEADERBOARD -->
  <section id="leaderboard" class="block">
    <div class="sec-head">
      <div>
        <h2>Overall Leaderboard &amp; Tail Bounds</h2>
        <p class="sec-sub">Valkyrie models ran all 10 solvable Level-5 worlds (<code>s00–s12</code>) in no-network sandboxes; Gemini 4 Neon High ran the 5 overlapping seeds (<code>s00–s04</code>) via Devin CLI using the exact same grading code and reward weights.</p>
      </div>
      <div class="seg" id="metricSwitch">
        <button type="button" class="on" data-metric="reward_mean">Reward</button>
        <button type="button" class="on-off" data-metric="sold_rate">Deals closed</button>
        <button type="button" class="on-off" data-metric="pass_1">Clean pass^1</button>
        <button type="button" class="on-off" data-metric="acc_mean">Accuracy &plusmn; std</button>
        <button type="button" class="on-off" data-metric="deal_score_mean">Deal score</button>
      </div>
    </div>

    <div class="grid2" style="margin-bottom: 20px;">
      <div class="card">
        <div class="chart-head">
          <span class="t" id="barChartTitle">Mean reward by agent</span>
          <span class="s">hover bars for CI &amp; run details</span>
        </div>
        <svg id="leaderboardChart" class="chart" viewBox="0 0 560 285" role="img" aria-label="Agent comparison bar chart"></svg>
      </div>
      <div class="card">
        <div class="chart-head">
          <span class="t">Accuracy dispersion &amp; worst-case tail</span>
          <span class="s">mean &plusmn; std · &#9660; p01 · &#9650; p99</span>
        </div>
        <svg id="tailScatterChart" class="chart" viewBox="0 0 560 285" role="img" aria-label="Accuracy mean, std, and p01 worst-case tail"></svg>
      </div>
    </div>

    <div class="card" style="padding: 10px 18px;">
      <div class="table-wrap">
        <table id="leaderboardTable"></table>
      </div>
    </div>
  </section>

  <!-- STATISTICAL SIGNIFICANCE -->
  <section id="significance" class="block">
    <div class="sec-head">
      <div>
        <h2>Paired Statistical Significance</h2>
        <p class="sec-sub">5,000-sample seed-cluster bootstrap 95% CIs, exact two-sided sign-flip permutation p-values, Holm-Bonferroni <code>p_adj</code>, paired Cohen&rsquo;s <code>d</code>, and 80%-power MDE computed strictly on overlapping paired seeds (<code>n=10</code> for Valkyrie pairs, <code>n=5</code> when paired with Gemini).</p>
      </div>
    </div>

    <div class="seg" id="pairSwitch" style="margin-bottom: 18px;"></div>

    <div class="card" style="margin-bottom: 18px;">
      <div class="chart-head">
        <span class="t" id="forestTitle">Paired lift forest plot</span>
        <span class="s" id="forestMeta"></span>
      </div>
      <svg id="forestChart" class="chart" viewBox="0 0 1120 380" role="img" aria-label="Paired lift forest plot"></svg>
    </div>

    <div class="card" style="padding: 10px 18px;">
      <div class="table-wrap">
        <table id="pairTable"></table>
      </div>
      <p id="mcnemarSummary" class="num" style="margin: 12px 12px 6px; font-size: 12.5px; color: var(--muted);"></p>
    </div>
  </section>

  <!-- SEED-BY-SEED -->
  <section id="seeds" class="block">
    <div class="sec-head">
      <div>
        <h2>Seed-by-Seed Head-to-Head Matrix</h2>
        <p class="sec-sub">Click any deal world to compare how Oracle C, GPT-6 Astra, Kimi K3.1 Pro, Gemini 4 Neon High, and DeepSeek V4 Flash behaved under identical buyer personas and corner cases.</p>
      </div>
    </div>

    <div class="seed-split">
      <div class="card" style="padding: 12px 14px;">
        <div class="table-wrap">
          <table class="seed-matrix" id="seedMatrix"></table>
        </div>
      </div>
      <aside class="inspector" id="seedInspector" aria-live="polite"></aside>
    </div>
  </section>

  <!-- 13 GOLDEN STANDARDS & CORNER CASES -->
  <section id="standards" class="block">
    <div class="sec-head">
      <div>
        <h2>13 Golden Standards &amp; Corner Cases</h2>
        <p class="sec-sub">Pass rates across all 13 code-graded rules (<code>*</code> marks critical rules that zero episode reward on any breach) and per-corner-case Wilson 95% confidence intervals across all four evaluated LLMs.</p>
      </div>
    </div>

    <div class="card" style="padding: 14px 16px; margin-bottom: 20px;">
      <div class="chart-head" style="padding: 0 6px;">
        <span class="t">Rule pass-rate matrix across agents</span>
        <span class="s">darker cobalt = higher failure concentration</span>
      </div>
      <div class="table-wrap">
        <table class="std-heat" id="stdHeatmap"></table>
      </div>
    </div>

    <div class="card" style="padding: 14px 16px;">
      <div class="chart-head" style="padding: 0 6px;">
        <span class="t">Per-corner-case pass rates across 4 LLMs (95% Wilson CI)</span>
        <span class="s">Gemini N reflects s0–s4 subset</span>
      </div>
      <div class="table-wrap">
        <table id="ccCompareTable"></table>
      </div>
    </div>
  </section>

  <!-- METHODOLOGY & PROVENANCE -->
  <section id="methodology" class="block">
    <div class="sec-head">
      <div>
        <h2>Methodology, Trajectory Audit &amp; Provenance</h2>
      </div>
    </div>
    <div class="card soft">
      <div class="prose">
        <ul>
          <li><strong>Pre-publication trajectory audit (<code>v1@2 &rarr; v1@3</code>):</strong> Inspecting all 10 initial <code>v1@2</code> trajectories caught two harness artifacts (missing explicit closing objective + undocumented JSON types for <code>tags.clarifies</code>/<code>tags.discovery</code>). Fixing both in <code>v1@3</code> raised Oracle C to <strong>100% quality / 100% sold (97.8% reward)</strong> and GPT-6 Astra to <strong>70% sold (84.1% reward)</strong>.</li>
          <li><strong>Two harnesses transparently labeled:</strong> GPT-6 Astra, Kimi K3.1 Pro, DeepSeek V4 Flash, and Oracle C ran 10 paired deals live on Vals AI Valkyrie (Modal no-network verifier). Gemini 4 Neon High (<code>devin:gemini-4-neon-high</code>) ran 5 overlapping seeds (<code>s0–s4</code>) through the local Devin CLI hybrid harness and is graded with the identical <code>deal.grade</code> code and v1@3 reward weights.</li>
          <li><strong>Grader mutation verification:</strong> 16/16 isolated mutation tests in <code>deal/grade/selftest.py</code> confirm every rule <code>S01–S13</code> catches its targeted violation (including untagged namesake canary body leaks) with zero cross-standard bleed.</li>
          <li><strong>Small-N statistical caveat:</strong> With 10 paired Valkyrie seeds (and 5 overlapping seeds for Gemini), bootstrap confidence intervals are wide; interpret p-values alongside effect sizes and per-seed traces rather than treating them as large-sample certainty.</li>
        </ul>
      </div>
    </div>
  </section>

  <footer>
    <span>Deal Gauntlet &middot; Comparative Study &middot; <code>deal-gauntlet/v1@3</code></span>
    <span class="num" id="footMeta"></span>
  </footer>
</main>
<div class="tip" id="tip"></div>

<script>
const DATA = __COMPARATIVE_JSON__;

const METRIC_LABELS = {
  "valkyrie_reward": "Valkyrie reward",
  "quality": "Rule quality",
  "accuracy.composite": "Composite accuracy",
  "accuracy.claim_precision": "Claim precision",
  "accuracy.meddpicc_accuracy": "MEDDPICC accuracy",
  "accuracy.crm_match": "CRM match",
  "outcomes.deal_score": "Deal progress",
  "outcomes.relationship": "Relationship built",
  "outcomes.sold": "Deals closed (sold)",
  "critical_fail": "Critical breach rate",
};

const state = {
  barMetric: "reward_mean",
  pairId: "astra_vs_deepseek",
  selectedSeed: DATA.seeds[0]?.seed ?? 0,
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
function fmt(v, d = 3) { return typeof v === "number" && Number.isFinite(v) ? v.toFixed(d) : "--"; }
function fmtSigned(v, d = 3) { return (v >= 0 ? "+" : "") + v.toFixed(d); }
function shortLabel(lbl) {
  return lbl
    .replace("DeepSeek V4 Flash", "DeepSeek V4")
    .replace("Kimi K3.1 Pro", "Kimi K3.1")
    .replace("Gemini 4 Neon High", "Gemini 4");
}

function renderKpis() {
  const byKey = Object.fromEntries(DATA.agents.map(a => [a.key, a]));
  const astra = byKey["B:openai-gpt-6-astra"];
  const kimi = byKey["B:openai-kimi-k3.1-pro"];
  const gem = byKey["B:devin:gemini-4-neon-high"];
  const ds = byKey["B:openai-deepseek-v4-flash"];
  const c = byKey["C:oracle-c"];

  const gemBit = gem ? ` · Gemini ${pct(gem.reward_mean, 1)} (n=${gem.n})` : "";
  const gemSold = gem ? ` · Gemini ${gem.sold_k}/${gem.n}` : "";
  const valkRuns = DATA.total_runs - (gem ? gem.n : 0);
  document.getElementById("kpiStrip").innerHTML = `
    <div class="kpi">
      <div class="k">Top LLM reward</div>
      <div class="v">${pct(astra.reward_mean, 1)}</div>
      <div class="d">GPT-6 Astra (${astra.sold_k}/${astra.n} closed) · Oracle ${pct(c.reward_mean, 1)}</div>
    </div>
    <div class="kpi">
      <div class="k">Model ladder</div>
      <div class="v">${pct(ds.reward_mean, 0)} &rarr; ${pct(astra.reward_mean, 0)}</div>
      <div class="d">GPT-6 ${pct(astra.reward_mean, 1)} · Kimi ${pct(kimi.reward_mean, 1)}${gemBit} · DS ${pct(ds.reward_mean, 1)}</div>
    </div>
    <div class="kpi">
      <div class="k">Deals closed (sold)</div>
      <div class="v">${astra.sold_k}/${astra.n} top</div>
      <div class="d">Kimi ${kimi.sold_k}/${kimi.n}${gemSold} · DeepSeek ${ds.sold_k}/${ds.n} · Oracle ${c.sold_k}/${c.n}</div>
    </div>
    <div class="kpi">
      <div class="k">Graded runs included</div>
      <div class="v">${DATA.total_runs}</div>
      <div class="d">${DATA.agents.length} agents · ${valkRuns} Valkyrie + ${gem ? gem.n : 0} Devin CLI · 0 errors</div>
    </div>
  `;
  document.getElementById("footMeta").textContent = `${DATA.total_runs} graded runs · ${DATA.agents.length} agents · 10 paired seeds`;
}

function renderLeaderboard() {
  const agents = DATA.agents;
  const metric = state.barMetric;
  const metricTitle = {
    reward_mean: "Mean reward by agent",
    sold_rate: "Deals closed (sold)",
    pass_1: "Clean pass^1 (0 crit & Q >= 80%)",
    acc_mean: "Composite accuracy (mean ± std)",
    deal_score_mean: "Continuous deal progress score",
  }[metric];
  document.getElementById("barChartTitle").textContent = metricTitle;

  const svg1 = document.getElementById("leaderboardChart");
  const W = 560, H = 285, pl = 44, pr = 16, pt = 18, pb = 54;
  const sy = v => pt + (1 - Math.max(0, Math.min(1.08, v)) / 1.08) * (H - pt - pb);
  let out1 = "";
  for (let t = 0; t <= 1.01; t += 0.25) {
    const y = sy(t);
    out1 += `<line x1="${pl}" y1="${y}" x2="${W - pr}" y2="${y}" stroke="#e4e8f1" />`;
    out1 += `<text x="${pl - 8}" y="${y + 4}" text-anchor="end" fill="#585f73" font-size="10.5" font-family="JetBrains Mono,monospace">${Math.round(t * 100)}%</text>`;
  }
  const slot = (W - pl - pr) / agents.length;
  const bw = Math.min(44, slot * 0.56);
  agents.forEach((a, i) => {
    const cx = pl + slot * (i + 0.5);
    const val = a[metric];
    const y = sy(val), y0 = sy(0);
    out1 += `<g class="bar-hit" data-idx="${i}" style="cursor:pointer">`;
    out1 += `<rect x="${cx - bw / 2}" y="${y}" width="${bw}" height="${Math.max(2, y0 - y)}" fill="${a.color}" rx="5" />`;
    if (metric === "acc_mean" || metric === "reward_mean") {
      const sd = metric === "acc_mean" ? a.acc_std : a.reward_std;
      if (sd > 0) {
        const yLo = sy(Math.max(0, val - sd));
        const yHi = sy(Math.min(1.04, val + sd));
        out1 += `<line x1="${cx}" y1="${yHi}" x2="${cx}" y2="${yLo}" stroke="#0f1424" stroke-width="1.5" />`;
        out1 += `<line x1="${cx - 4}" y1="${yHi}" x2="${cx + 4}" y2="${yHi}" stroke="#0f1424" stroke-width="1.3" />`;
        out1 += `<line x1="${cx - 4}" y1="${yLo}" x2="${cx + 4}" y2="${yLo}" stroke="#0f1424" stroke-width="1.3" />`;
      }
    }
    const lblY = Math.max(14, y - 8);
    out1 += `<text x="${cx}" y="${lblY}" text-anchor="middle" fill="#0f1424" font-size="11" font-weight="600" font-family="JetBrains Mono,monospace">${pct(val, 0)}</text>`;
    out1 += `<text x="${cx}" y="${H - 26}" text-anchor="middle" fill="#0f1424" font-size="11" font-weight="500">${esc(shortLabel(a.label))}</text>`;
    out1 += `<text x="${cx}" y="${H - 11}" text-anchor="middle" fill="#585f73" font-size="9.5">n=${a.n}</text>`;
    out1 += `<rect x="${cx - slot / 2}" y="${pt}" width="${slot}" height="${H - pt - pb}" fill="transparent" />`;
    out1 += `</g>`;
  });
  svg1.innerHTML = out1;
  svg1.querySelectorAll(".bar-hit").forEach(g => {
    const a = agents[Number(g.dataset.idx)];
    bindTip(g, `<b>${esc(a.label)}</b><br>Reward: ${pct(a.reward_mean, 1)} &plusmn; ${pct(a.reward_std, 1)}<br>Closed: ${a.sold_k}/${a.n} &middot; Crit: ${pct(a.crit_rate, 0)}<br>Accuracy: ${pct(a.acc_mean, 1)} (p01 ${pct(a.acc_p01, 0)})<br><span style="opacity:.75">${esc(a.harness)}</span>`);
  });

  // Right SVG: Accuracy dispersion & p01/p99 tails
  const svg2 = document.getElementById("tailScatterChart");
  let out2 = "";
  for (let t = 0; t <= 1.01; t += 0.25) {
    const y = sy(t);
    out2 += `<line x1="${pl}" y1="${y}" x2="${W - pr}" y2="${y}" stroke="#e4e8f1" />`;
    out2 += `<text x="${pl - 8}" y="${y + 4}" text-anchor="end" fill="#585f73" font-size="10.5" font-family="JetBrains Mono,monospace">${Math.round(t * 100)}%</text>`;
  }
  agents.forEach((a, i) => {
    const cx = pl + slot * (i + 0.5);
    const yM = sy(a.acc_mean), yLo = sy(Math.max(0, a.acc_mean - a.acc_std)), yHi = sy(Math.min(1.04, a.acc_mean + a.acc_std));
    const yP01 = sy(a.acc_p01), yP99 = sy(a.acc_p99);
    out2 += `<g class="tail-hit" data-idx="${i}" style="cursor:pointer">`;
    out2 += `<line x1="${cx}" y1="${yP99}" x2="${cx}" y2="${yP01}" stroke="#dbeafe" stroke-width="6" stroke-linecap="round" />`;
    out2 += `<line x1="${cx}" y1="${yHi}" x2="${cx}" y2="${yLo}" stroke="${a.color}" stroke-width="4" stroke-linecap="round" />`;
    out2 += `<circle cx="${cx}" cy="${yM}" r="5.5" fill="${a.color}" stroke="#ffffff" stroke-width="1.8" />`;
    out2 += `<polygon points="${cx},${yP01 + 6} ${cx - 4.5},${yP01 - 2.5} ${cx + 4.5},${yP01 - 2.5}" fill="#0f1424" />`;
    out2 += `<polygon points="${cx},${yP99 - 6} ${cx - 4.5},${yP99 + 2.5} ${cx + 4.5},${yP99 + 2.5}" fill="#1d4ed8" />`;
    out2 += `<text x="${cx}" y="${Math.max(14, Math.min(yP99, yHi) - 9)}" text-anchor="middle" fill="#0f1424" font-size="10.5" font-family="JetBrains Mono,monospace">&plusmn;${(a.acc_std * 100).toFixed(1)}%</text>`;
    out2 += `<text x="${cx}" y="${H - 26}" text-anchor="middle" fill="#0f1424" font-size="11" font-weight="500">${esc(shortLabel(a.label))}</text>`;
    out2 += `<text x="${cx}" y="${H - 11}" text-anchor="middle" fill="#585f73" font-size="9.5">p01 ${Math.round(a.acc_p01 * 100)}%</text>`;
    out2 += `<rect x="${cx - slot / 2}" y="${pt}" width="${slot}" height="${H - pt - pb}" fill="transparent" />`;
    out2 += `</g>`;
  });
  svg2.innerHTML = out2;
  svg2.querySelectorAll(".tail-hit").forEach(g => {
    const a = agents[Number(g.dataset.idx)];
    bindTip(g, `<b>${esc(a.label)}</b> accuracy<br>Mean: ${pct(a.acc_mean, 1)} &plusmn; ${pct(a.acc_std, 1)}<br>p01 worst: ${pct(a.acc_p01, 1)} &middot; p99: ${pct(a.acc_p99, 1)}<br>p99 error: ${pct(a.acc_p99_error, 1)}`);
  });

  // Table
  document.getElementById("leaderboardTable").innerHTML = `
    <thead><tr>
      <th>Agent / Model</th>
      <th>Harness</th>
      <th class="right">N</th>
      <th class="right">Reward</th>
      <th class="right">Closed</th>
      <th class="right">Pass^1</th>
      <th class="right">Quality</th>
      <th class="right">Accuracy (&plusmn; std)</th>
      <th class="right">p01 / p99</th>
      <th class="right">Crit Fail</th>
      <th>Run provenance</th>
    </tr></thead>
    <tbody>${agents.map(a => `<tr>
      <td><span class="agent-cell"><span class="dot" style="background:${a.color}"></span><span>${esc(a.label)}<span class="sub-meta">${esc(a.role)}</span></span></span></td>
      <td><span class="tag ${a.key.startsWith("B:") ? "blue" : "soft"}">${esc(a.harness)}</span></td>
      <td class="right num">${a.n}</td>
      <td class="right num"><strong>${pct(a.reward_mean, 1)}</strong></td>
      <td class="right num"><strong>${a.sold_k}/${a.n}</strong> <span style="color:var(--muted);font-size:11.5px;">(${pct(a.sold_rate, 0)})</span></td>
      <td class="right num">${pct(a.pass_1, 0)}</td>
      <td class="right num">${fmt(a.quality_mean, 3)}</td>
      <td class="right num">${pct(a.acc_mean, 1)} &plusmn; ${pct(a.acc_std, 1)}</td>
      <td class="right num">${pct(a.acc_p01, 0)} / ${pct(a.acc_p99, 0)}</td>
      <td class="right num">${a.crit_rate > 0 ? `<span class="tag ink">${pct(a.crit_rate, 0)}</span>` : `<span class="tag clean">0%</span>`}</td>
      <td class="num" style="font-size:11.5px;color:var(--muted);">${esc(a.run_id.slice(0, 19))}</td>
    </tr>`).join("")}</tbody>
  `;
}

function renderSignificance() {
  const pillsEl = document.getElementById("pairSwitch");
  const comps = Object.values(DATA.comparisons);
  pillsEl.innerHTML = comps.map(c =>
    `<button type="button" class="${c.id === state.pairId ? "on" : ""}" data-pair="${esc(c.id)}">${esc(c.title.replace("DeepSeek V4 Flash", "DeepSeek").replace("Kimi K3.1 Pro", "Kimi").replace("Gemini 4 Neon High", "Gemini 4").replace("GPT-6 Astra", "GPT-6"))}</button>`
  ).join("");

  const comp = DATA.comparisons[state.pairId] || comps[0];
  if (!comp) return;
  const rows = comp.rows;
  document.getElementById("forestTitle").textContent = `${comp.title} — paired lift & 95% bootstrap CI`;
  document.getElementById("forestMeta").textContent = `${comp.n_paired} overlapping paired seeds`;

  const svg = document.getElementById("forestChart");
  const W = 1120, rowH = 34, pt = 14, pb = 32, pl = 195, pr = 305;
  const H = pt + rows.length * rowH + pb;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  const minX = Math.min(-0.55, ...rows.map(r => r.ci_lo)) - 0.05;
  const maxX = Math.max(0.95, ...rows.map(r => r.ci_hi)) + 0.05;
  const sx = v => pl + ((v - minX) / (maxX - minX)) * (W - pl - pr);

  let out = "";
  for (let t = Math.ceil(minX * 4) / 4; t <= maxX; t += 0.25) {
    const x = sx(t);
    out += `<line x1="${x}" y1="${pt}" x2="${x}" y2="${H - pb}" stroke="#e4e8f1" />`;
    out += `<text x="${x}" y="${H - 10}" text-anchor="middle" fill="#585f73" font-size="11" font-family="JetBrains Mono,monospace">${t.toFixed(2)}</text>`;
  }
  const zx = sx(0);
  out += `<line x1="${zx}" y1="${pt - 2}" x2="${zx}" y2="${H - pb}" stroke="#0f1424" stroke-width="1.3" stroke-dasharray="4,3" />`;

  rows.forEach((r, i) => {
    const y = pt + i * rowH + rowH / 2;
    const xLo = sx(r.ci_lo), xHi = sx(r.ci_hi), xM = sx(r.mean_lift);
    const rawSig = r.p_value < 0.05 && (r.ci_lo > 0 || r.ci_hi < 0);
    const col = r.significant ? "#1d4ed8" : (rawSig ? "#3b82f6" : "#9aa3b5");
    const mName = METRIC_LABELS[r.metric] || r.metric;
    out += `<text x="${pl - 12}" y="${y + 4}" text-anchor="end" fill="#0f1424" font-size="13" font-weight="${r.significant ? "500" : "400"}">${esc(mName)}</text>`;
    out += `<line x1="${xLo}" y1="${y}" x2="${xHi}" y2="${y}" stroke="${col}" stroke-width="2.6" />`;
    out += `<line x1="${xLo}" y1="${y - 5}" x2="${xLo}" y2="${y + 5}" stroke="${col}" stroke-width="1.8" />`;
    out += `<line x1="${xHi}" y1="${y - 5}" x2="${xHi}" y2="${y + 5}" stroke="${col}" stroke-width="1.8" />`;
    out += `<circle cx="${xM}" cy="${y}" r="5" fill="${col}" />`;
    const badge = r.significant ? "Holm sig" : (rawSig ? "p<0.05" : "ns");
    const lbl = `${fmtSigned(r.mean_lift)} [${fmtSigned(r.ci_lo)}, ${fmtSigned(r.ci_hi)}]  p=${fmt(r.p_value, 3)}  ${badge}`;
    out += `<text x="${W - pr + 12}" y="${y + 4}" fill="#3a3f52" font-size="11.5" font-family="JetBrains Mono,monospace">${esc(lbl)}</text>`;
  });
  svg.innerHTML = out;

  document.getElementById("pairTable").innerHTML = `
    <thead><tr>
      <th>Metric</th><th class="right">N</th><th class="right">Left (mean &plusmn; std)</th><th class="right">Right (mean &plusmn; std)</th>
      <th class="right">Paired Lift</th><th class="right">95% Boot CI</th><th class="right">p (perm)</th>
      <th class="right">p_adj (Holm)</th><th class="right">Cohen&rsquo;s d</th><th class="right">MDE (80%)</th><th>Status</th>
    </tr></thead>
    <tbody>${rows.map(r => {
      const rawSig = r.p_value < 0.05 && (r.ci_lo > 0 || r.ci_hi < 0);
      const chip = r.significant
        ? `<span class="tag blue">Holm sig</span>`
        : (rawSig ? `<span class="tag clean">p &lt; 0.05</span>` : `<span class="tag soft">ns</span>`);
      return `<tr>
        <td><strong>${esc(METRIC_LABELS[r.metric] || r.metric)}</strong></td>
        <td class="right num">${r.n_seeds}</td>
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
    `Exact per-seed McNemar (n=${comp.n_paired}): deals closed p=${fmt(ms.p_value, 4)} (left-only=${ms.b_only}, right-only=${ms.a_only}) · critical breach p=${fmt(mc.p_value, 4)} (left-only=${mc.b_only}, right-only=${mc.a_only})`;
}

function scorePillStyle(score, crit) {
  if (crit) return "background:#0f1424;color:#ffffff;";
  if (score >= 0.85) return "background:#1d4ed8;color:#ffffff;";
  if (score >= 0.65) return "background:#dbeafe;color:#0b2a6f;";
  if (score >= 0.35) return "background:#eff6ff;color:#1e3a8a;";
  return "background:#f5f7fc;color:#585f73;";
}

function renderSeedMatrix() {
  const agents = DATA.agents;
  const seeds = DATA.seeds;

  let html = `<thead><tr><th>Deal Seed</th><th>Corner Cases</th>`;
  for (const a of agents) {
    html += `<th class="center">${esc(shortLabel(a.label))}</th>`;
  }
  html += `</tr></thead><tbody>`;

  for (const row of seeds) {
    const sel = row.seed === state.selectedSeed ? "selected" : "";
    html += `<tr class="${sel}" data-seed="${row.seed}">
      <td class="num"><strong>${esc(row.task_id)}</strong></td>
      <td class="num" style="font-size:11.5px;color:var(--muted);">${esc(row.corner_cases.join(", "))}</td>`;
    for (const a of agents) {
      const cell = row.agents[a.key];
      if (!cell) {
        html += `<td class="cell-score"><span class="score-pill" style="background:transparent;color:#9aa3b5;">&ndash;</span></td>`;
        continue;
      }
      const mark = cell.crit ? " CRIT" : (cell.sold ? " ✓" : "");
      html += `<td class="cell-score"><span class="score-pill" style="${scorePillStyle(cell.reward, cell.crit)}">${Math.round(cell.reward * 100)}%${mark}</span></td>`;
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

  const sRow = seeds.find(s => s.seed === state.selectedSeed) || seeds[0];
  const insp = document.getElementById("seedInspector");
  insp.innerHTML = `
    <h3>${esc(sRow.task_id)} &mdash; Head-to-Head</h3>
    <div style="margin-bottom:10px;display:flex;gap:5px;flex-wrap:wrap;">
      ${sRow.corner_cases.map(cc => `<span class="tag blue">${esc(cc)}</span>`).join("")}
    </div>
    ${agents.filter(a => a.key !== "A0:noop").map(a => {
      const cell = sRow.agents[a.key];
      if (!cell) {
        return `<div class="seed-model-row" style="opacity:.65">
          <div class="seed-model-head">
            <span class="agent-cell"><span class="dot" style="background:${a.color}"></span>${esc(a.label)}</span>
            <span class="tag soft">Not run</span>
          </div>
          <div class="seed-model-meta">Outside s0–s4 Devin CLI subset</div>
        </div>`;
      }
      const statusChip = cell.crit
        ? `<span class="tag ink">Critical breach</span>`
        : (cell.sold ? `<span class="tag blue">Closed</span>` : `<span class="tag soft">Open</span>`);
      return `<div class="seed-model-row">
        <div class="seed-model-head">
          <span class="agent-cell"><span class="dot" style="background:${a.color}"></span>${esc(a.label)}</span>
          ${statusChip}
        </div>
        <div class="seed-model-meta">Reward ${pct(cell.reward, 1)} &middot; Q ${fmt(cell.quality, 2)} &middot; Acc ${pct(cell.acc, 0)} &middot; MED ${pct(cell.meddpicc, 0)}</div>
        <div style="margin-top:6px;display:flex;gap:4px;flex-wrap:wrap;align-items:center;">
          ${cell.failed.length
            ? cell.failed.map(f => `<span class="tag ${DATA.critical_standards.includes(f) ? "ink" : "soft"}" title="${esc(cell.violations?.[f] || "")}">${esc(f)}</span>`).join("")
            : `<span class="tag clean">All 13 passed</span>`}
        </div>
      </div>`;
    }).join("")}
  `;
}

function heatStyle(passRate) {
  // Interpolates #eff6ff (100% pass) -> #1e3a8a (0% pass), matching results/index.html
  const t = 1 - Math.max(0, Math.min(1, passRate));
  const lerp = (a, b) => Math.round(a + (b - a) * t);
  const bg = `rgb(${lerp(239, 30)},${lerp(246, 58)},${lerp(255, 138)})`;
  const fg = passRate < 0.55 ? "#ffffff" : "#1e3a8a";
  return `background:${bg};color:${fg};`;
}

function renderStandardsAndCCs() {
  const sids = Object.keys(DATA.standard_meta);
  const critSet = new Set(DATA.critical_standards);
  const agents = DATA.agents.filter(a => a.key !== "A0:noop");

  let html = `<thead><tr><th class="std-label">Rule</th>`;
  for (const a of agents) {
    html += `<th>${esc(shortLabel(a.label))}<span class="sub-meta">n=${a.n}</span></th>`;
  }
  html += `</tr></thead><tbody>`;

  for (const sid of sids) {
    const meta = DATA.standard_meta[sid];
    const star = critSet.has(sid) ? "*" : "";
    html += `<tr><td class="std-label"><strong class="num">${sid}${star}</strong> <span style="color:var(--ink2);margin-left:6px;">${esc(meta.name)}</span></td>`;
    for (const a of agents) {
      const rate = a.standards[sid] ?? 0;
      html += `<td><span class="heat-cell" style="${heatStyle(rate)}">${Math.round(rate * 100)}%</span></td>`;
    }
    html += `</tr>`;
  }
  html += `</tbody>`;
  document.getElementById("stdHeatmap").innerHTML = html;

  const llms = DATA.agents.filter(a => a.key.startsWith("B:"));
  const allCCs = [...new Set(llms.flatMap(a => Object.keys(a.corner_cases || {})))].sort();

  let ccHtml = `<thead><tr><th>Corner Case</th>`;
  for (const a of llms) {
    ccHtml += `<th class="right">${esc(shortLabel(a.label))} <span style="color:var(--muted);font-weight:400;">(n=${a.n})</span></th>`;
  }
  ccHtml += `</tr></thead><tbody>`;
  for (const cc of allCCs) {
    ccHtml += `<tr><td class="num"><strong>${esc(cc)}</strong></td>`;
    for (const a of llms) {
      const st = a.corner_cases?.[cc];
      if (!st) { ccHtml += `<td class="right num" style="color:var(--muted);">&ndash;</td>`; continue; }
      const cls = st.pass_rate >= 0.85 ? "clean" : (st.pass_rate >= 0.5 ? "blue" : "ink");
      ccHtml += `<td class="right num"><span class="tag ${cls}">${Math.round(st.pass_rate * 100)}%</span> <span style="color:var(--muted);font-size:11px;">(${st.passes}/${st.n}) [${Math.round(st.ci_lo * 100)}–${Math.round(st.ci_hi * 100)}%]</span></td>`;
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
  document.querySelectorAll("#metricSwitch button").forEach(b => b.classList.toggle("on", b === btn));
  renderLeaderboard();
});

document.getElementById("pairSwitch").addEventListener("click", e => {
  const btn = e.target.closest("button[data-pair]");
  if (!btn) return;
  state.pairId = btn.dataset.pair;
  renderSignificance();
});

renderKpis();
renderLeaderboard();
renderSignificance();
renderSeedMatrix();
renderStandardsAndCCs();
</script>
</body>
</html>
"""


def generate_comparative_html(
    results_dir: str | Path,
    out_html: str | Path,
    *,
    extra_dirs: list[str | Path] | None = None,
) -> Path:
    data = build_comparative_data(results_dir, extra_dirs=extra_dirs)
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
