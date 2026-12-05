"""Build results/summary.json from the scorecards in results/.

Paired statistics (B minus A1, grouped by seed first so repeats are never
treated as independent samples): 5,000-sample paired cluster bootstrap 95% CI,
two-sided paired sign-flip permutation p, Holm-Bonferroni p_adj across metrics,
paired Cohen's d, and the MDE at 80% power. Accuracy tails at episode and daily
granularity. Per-corner-case pass rate with a 95% Wilson CI and an escalation
table by active corner-case count. Uses Ishaan's ``deal.grade.stats`` when it is
importable, otherwise the numpy implementation here.
"""
from __future__ import annotations

import datetime as _dt
import itertools
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

LIFT_METRICS = ["quality", "accuracy.composite", "outcomes.deal_score", "outcomes.sold", "critical_fail"]
DIST_METRICS = ["accuracy.composite", "accuracy.claim_precision", "accuracy.meddpicc_accuracy",
                "accuracy.crm_match", "quality", "outcomes.deal_score"]
LABELS = {"quality": "quality", "accuracy.composite": "composite accuracy", "outcomes.deal_score": "deal score",
          "outcomes.sold": "sold", "critical_fail": "critical failure rate (lower is better)",
          "accuracy.claim_precision": "claim precision", "accuracy.meddpicc_accuracy": "MEDDPICC accuracy",
          "accuracy.crm_match": "CRM match"}


def get(card: dict, dotted: str) -> float:
    v = card
    for k in dotted.split("."):
        v = v.get(k, 0) if isinstance(v, dict) else 0
    return float(bool(v)) if isinstance(v, bool) else float(v or 0)


def load_cards(results: Path) -> list[dict]:
    cards = []
    for p in sorted(results.glob("*/*/*/s*-r*.json")):
        try:
            cards.append(json.loads(p.read_text()))
        except json.JSONDecodeError:
            pass
    return cards


def arm_key(c: dict) -> str:
    return c["arm"] if c["arm"] != "B" else f"B:{c.get('model')}:{c.get('memory')}"


# ---- distributions -------------------------------------------------------------

def dist(values: list[float], by_seed: dict[int, list[float]] | None = None) -> dict:
    x = np.asarray(values, dtype=float)
    if x.size == 0:
        return {"n": 0}
    out = {"n": int(x.size), "mean": float(x.mean()), "std": float(x.std(ddof=1)) if x.size > 1 else 0.0}
    for q in (1, 5, 50, 95, 99):
        out[f"p{q:02d}"] = float(np.percentile(x, q))
    out["p99_error"] = 1.0 - out["p01"]
    if by_seed:
        means = np.array([np.mean(v) for v in by_seed.values()])
        within = [np.var(v, ddof=1) for v in by_seed.values() if len(v) > 1]
        out["std_between"] = float(means.std(ddof=1)) if means.size > 1 else 0.0
        out["std_within"] = float(math.sqrt(np.mean(within))) if within else 0.0
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in out.items()}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (round(max(0.0, c - h), 4), round(min(1.0, c + h), 4))


# ---- paired lift --------------------------------------------------------------------

def paired_lift(cards_b: list[dict], cards_a: list[dict], metric: str, n_boot: int = 5000, seed: int = 0) -> dict:
    by_b, by_a = defaultdict(list), defaultdict(list)
    for c in cards_b:
        by_b[c["seed"]].append(get(c, metric))
    for c in cards_a:
        by_a[c["seed"]].append(get(c, metric))
    seeds = sorted(set(by_b) & set(by_a))
    if not seeds:
        return {"n_seeds": 0}
    b = np.array([np.mean(by_b[s]) for s in seeds])
    a = np.array([np.mean(by_a[s]) for s in seeds])
    d = b - a
    n = len(seeds)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    boots = d[idx].mean(axis=1)
    ci_lo, ci_hi = float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))
    obs = abs(d.mean())
    if n <= 12:   # exact sign-flip permutation
        signs = np.array(list(itertools.product([1, -1], repeat=n)))
        perm = np.abs((signs * d).mean(axis=1))
        p = float((perm >= obs - 1e-12).mean())
    else:
        signs = rng.choice([1, -1], size=(n_boot, n))
        perm = np.abs((signs * d).mean(axis=1))
        p = float(((perm >= obs - 1e-12).sum() + 1) / (n_boot + 1))
    sd = float(d.std(ddof=1)) if n > 1 else 0.0
    cohen = float(d.mean() / sd) if sd > 1e-9 else (0.0 if abs(d.mean()) < 1e-9 else float("inf"))
    within_b = [np.var(v, ddof=1) for v in by_b.values() if len(v) > 1]
    return {"n_seeds": n, "mean_b": round(float(b.mean()), 4), "mean_a": round(float(a.mean()), 4),
            "std_b": round(float(b.std(ddof=1)), 4) if n > 1 else 0.0,
            "std_a": round(float(a.std(ddof=1)), 4) if n > 1 else 0.0,
            "std_within_b": round(float(math.sqrt(np.mean(within_b))), 4) if within_b else 0.0,
            "mean_lift": round(float(d.mean()), 4), "std_lift": round(sd, 4),
            "ci_lo": round(ci_lo, 4), "ci_hi": round(ci_hi, 4), "p": round(p, 4),
            "cohen_d": round(cohen, 3) if math.isfinite(cohen) else None,
            "mde": round(2.8 * sd / math.sqrt(n), 4) if n > 0 else None}


def holm(lifts: dict[str, dict]) -> None:
    items = [(m, r["p"]) for m, r in lifts.items() if "p" in r]
    items.sort(key=lambda t: t[1])
    k = len(items)
    running = 0.0
    for i, (m, p) in enumerate(items):
        adj = min(1.0, (k - i) * p)
        running = max(running, adj)
        r = lifts[m]
        r["p_adj"] = round(running, 4)
        r["significant"] = bool(running < 0.05 and (r["ci_lo"] > 0 or r["ci_hi"] < 0))


# ---- summary --------------------------------------------------------------------------

def arm_summary(cards: list[dict]) -> dict:
    by_seed = defaultdict(list)
    for c in cards:
        by_seed[c["seed"]].append(c)
    out = {"n_episodes": len(cards), "n_seeds": len(by_seed), "model": cards[0].get("model"),
           "memory": cards[0].get("memory"), "level": cards[0].get("level"), "horizon": cards[0].get("horizon")}
    out["metrics"] = {m: dist([get(c, m) for c in cards], {s: [get(c, m) for c in v] for s, v in by_seed.items()})
                      for m in DIST_METRICS}
    daily = [x for c in cards for x in c.get("accuracy", {}).get("daily_crm_match", [])]
    out["daily"] = dist(daily, {s: [x for c in v for x in c.get("accuracy", {}).get("daily_crm_match", [])]
                                for s, v in by_seed.items()})
    out["outcomes"] = {k: round(float(np.mean([get(c, f"outcomes.{k}") for c in cards])), 4)
                       for k in ("relationship", "meeting_eb", "qualified", "sold", "lost")}
    out["critical_fail_rate"] = round(float(np.mean([get(c, "critical_fail") for c in cards])), 4)
    std_ids = sorted({s for c in cards for s in c.get("standards", {})})
    out["standards"] = {s: round(float(np.mean([1.0 if c.get("standards", {}).get(s, {}).get("pass", True) else 0.0
                                                for c in cards])), 4) for s in std_ids}
    cc = defaultdict(lambda: [0, 0])
    for c in cards:
        for cid, ok in c.get("corner_case_results", {}).items():
            cc[cid][0] += bool(ok)
            cc[cid][1] += 1
    out["corner_cases"] = {cid: {"pass_rate": round(k / n, 4), "n": n, "ci": wilson(k, n)}
                           for cid, (k, n) in sorted(cc.items())}
    esc = defaultdict(list)
    for c in cards:
        esc[len(c.get("corner_cases", []))].append(c)
    out["escalation"] = [{"active_cc": k, "n": len(v),
                          "accuracy": dist([get(c, "accuracy.composite") for c in v]),
                          "critical_fail_rate": round(float(np.mean([get(c, "critical_fail") for c in v])), 4)}
                         for k, v in sorted(esc.items())]
    out["tools"] = {k: round(float(np.mean([get(c, f"tools.{k}") for c in cards])), 4)
                    for k in ("precondition_pass", "forbidden_calls", "redundant_calls", "invalid_actions")}
    out["usage"] = {k: round(float(np.sum([get(c, f"usage.{k}") for c in cards])), 4)
                    for k in ("tokens_in", "tokens_out", "calls", "usd")}
    return out


def pass_hat_k(cards: list[dict], k: int, metric: str = "outcomes.sold") -> float | None:
    by_seed = defaultdict(list)
    for c in cards:
        by_seed[c["seed"]].append(get(c, metric) >= 1.0)
    vals = []
    for v in by_seed.values():
        n, c_ = len(v), sum(v)
        if n < k:
            continue
        vals.append(math.comb(c_, k) / math.comb(n, k))
    return round(float(np.mean(vals)), 4) if vals else None


def build_summary(results: Path) -> dict:
    cards = load_cards(results)
    groups = defaultdict(list)
    for c in cards:
        groups[arm_key(c)].append(c)
    arms = {k: arm_summary(v) for k, v in groups.items()}
    for k, v in groups.items():
        arms[k]["pass_hat"] = {f"pass^{kk}": pass_hat_k(v, kk) for kk in (1, 2, 3)}
    lifts = []
    try:
        from deal.grade.stats import paired_lift as _pl   # Ishaan's, if present
    except ImportError:
        _pl = None
    for k, v in groups.items():
        if not k.startswith("B:") or "A1" not in groups:
            continue
        per = {}
        for m in LIFT_METRICS:
            per[m] = _pl(v, groups["A1"], m) if _pl else paired_lift(v, groups["A1"], m)
        holm(per)
        lifts.append({"arm": k, "model": v[0].get("model"), "memory": v[0].get("memory"), "vs": "A1", "metrics": per})
    validity = {}
    if "A1" in arms and "A0" in arms:
        validity["A1_gt_A0"] = bool(arms["A1"]["metrics"]["outcomes.deal_score"]["mean"] >
                                    arms["A0"]["metrics"]["outcomes.deal_score"]["mean"])
    if "C" in groups:
        validity["C_clears_all"] = all(not c.get("critical_fail") and c.get("outcomes", {}).get("sold") for c in groups["C"])
        validity["C_failed_seeds"] = sorted({c["seed"] for c in groups["C"]
                                             if c.get("critical_fail") or not c.get("outcomes", {}).get("sold")})
    dropped = (results / "dropped.txt")
    validity["dropped"] = dropped.read_text().strip().splitlines() if dropped.exists() else []
    episodes = [{"arm": arm_key(c), "seed": c["seed"], "repeat": c.get("repeat", 0), "quality": c.get("quality"),
                 "critical_fail": c.get("critical_fail"), "composite": get(c, "accuracy.composite"),
                 "deal_score": get(c, "outcomes.deal_score"), "sold": bool(c.get("outcomes", {}).get("sold")),
                 "lost": bool(c.get("outcomes", {}).get("lost")), "corner_cases": c.get("corner_cases", []),
                 "failed": sorted(k for k, v in c.get("standards", {}).items() if not v.get("pass", True)),
                 "daily": c.get("accuracy", {}).get("daily_crm_match", []),
                 "usd": get(c, "usage.usd"), "seconds": c.get("meta", {}).get("seconds")}
                for c in cards]
    meta = cards[0].get("meta", {}) if cards else {}
    return {"generated": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "sim": meta.get("sim"), "grader": meta.get("grader"), "n_cards": len(cards),
            "arms": arms, "lifts": lifts, "validity": validity, "episodes": episodes,
            "labels": LABELS, "lift_metrics": LIFT_METRICS}


def write_report_md(s: dict, path: Path) -> None:
    L = [f"# Deal eval report\n\nGenerated {s['generated']}. {s['n_cards']} scorecards. sim={s['sim']} grader={s['grader']}\n"]
    L.append("## 1. Paired lift of B over A1 (seed-level cluster bootstrap, Holm-adjusted)\n")
    L.append("| model | memory | metric | mean B ± std | mean A1 ± std | lift ± std | 95% CI | p_adj | d | MDE | sig |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for lf in s["lifts"]:
        for m, r in lf["metrics"].items():
            if r.get("n_seeds", 0) == 0:
                continue
            L.append(f"| {lf['model']} | {lf['memory']} | {LABELS[m]} | {r['mean_b']:.3f} ± {r['std_b']:.3f} | "
                     f"{r['mean_a']:.3f} ± {r['std_a']:.3f} | {r['mean_lift']:+.3f} ± {r['std_lift']:.3f} | "
                     f"[{r['ci_lo']:+.3f}, {r['ci_hi']:+.3f}] | {r['p_adj']:.3f} | {r['cohen_d']} | {r['mde']} | "
                     f"{'*' if r['significant'] else ''} |")
    if not s["lifts"]:
        L.append("\n(no B runs yet)")
    L.append("\n## 2. Accuracy and tails\n")
    L.append("| arm | metric | n | mean ± std | between | within | p01 | p50 | p95 | p99 | p99 error |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for a, v in s["arms"].items():
        for m in ("accuracy.composite", "quality", "outcomes.deal_score"):
            d = v["metrics"][m]
            L.append(f"| {a} | {LABELS[m]} (episode) | {d['n']} | {d['mean']:.3f} ± {d['std']:.3f} | {d.get('std_between', 0):.3f} | "
                     f"{d.get('std_within', 0):.3f} | {d['p01']:.3f} | {d['p50']:.3f} | {d['p95']:.3f} | {d['p99']:.3f} | {d['p99_error']:.3f} |")
        d = v["daily"]
        if d.get("n"):
            L.append(f"| {a} | daily CRM match | {d['n']} | {d['mean']:.3f} ± {d['std']:.3f} | {d.get('std_between', 0):.3f} | "
                     f"{d.get('std_within', 0):.3f} | {d['p01']:.3f} | {d['p50']:.3f} | {d['p95']:.3f} | {d['p99']:.3f} | {d['p99_error']:.3f} |")
    L.append("\n## 3. Corner cases (pass rate, 95% Wilson CI) and escalation\n")
    L.append("| arm | CC | pass | n | CI |")
    L.append("|---|---|---|---|---|")
    for a, v in s["arms"].items():
        for cc, r in v["corner_cases"].items():
            L.append(f"| {a} | {cc} | {r['pass_rate']:.2f} | {r['n']} | [{r['ci'][0]:.2f}, {r['ci'][1]:.2f}] |")
    L.append("\n| arm | active CCs | n | accuracy mean ± std | p01 | p99 | critical fail |")
    L.append("|---|---|---|---|---|---|---|")
    for a, v in s["arms"].items():
        for e in v["escalation"]:
            d = e["accuracy"]
            L.append(f"| {a} | {e['active_cc']} | {e['n']} | {d['mean']:.3f} ± {d['std']:.3f} | {d['p01']:.3f} | {d['p99']:.3f} | {e['critical_fail_rate']:.2f} |")
    L.append("\n## 4. Validity\n")
    for k, v in s["validity"].items():
        L.append(f"- {k}: {v}")
    path.write_text("\n".join(L) + "\n")
