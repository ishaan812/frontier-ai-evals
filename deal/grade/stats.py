from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from .ladder import compute_frontier, next_stress_seeds

LIFT_METRICS: tuple[str, ...] = (
    "quality",
    "accuracy.composite",
    "accuracy.claim_precision",
    "accuracy.meddpicc_accuracy",
    "accuracy.crm_match",
    "outcomes.deal_score",
    "outcomes.relationship",
    "outcomes.meeting_eb",
    "outcomes.sold",
    "critical_fail",
)

ACCURACY_METRICS: tuple[str, ...] = (
    "accuracy.composite",
    "accuracy.claim_precision",
    "accuracy.meddpicc_accuracy",
    "accuracy.crm_match",
    "quality",
    "outcomes.deal_score",
)


def extract_metric(card: dict[str, Any], metric: str) -> float:
    cur: Any = card
    for part in metric.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return 0.0
    if isinstance(cur, bool):
        return 1.0 if cur else 0.0
    return float(cur)


def _cluster_key(card: dict[str, Any]) -> tuple[int, int]:
    """Pairs by (level, seed) so multi-level sweeps stay strictly aligned without collapsing levels."""
    return (int(card.get("level", 0)), int(card["seed"]))


def _group_by_seed(cards: list[dict[str, Any]], metric: str) -> dict[tuple[int, int], list[float]]:
    grouped: dict[tuple[int, int], list[float]] = defaultdict(list)
    for c in cards:
        grouped[_cluster_key(c)].append(extract_metric(c, metric))
    return dict(grouped)


def _variance_decomposition(by_seed: dict[Any, list[float]]) -> tuple[float, float, float]:
    """Returns (std_overall, std_between_seeds, std_within_seed_repeats)."""
    all_vals = [v for vals in by_seed.values() for v in vals]
    std_overall = float(np.std(all_vals, ddof=1)) if len(all_vals) > 1 else 0.0
    seed_means = [float(np.mean(vals)) for vals in by_seed.values() if vals]
    std_between = float(np.std(seed_means, ddof=1)) if len(seed_means) > 1 else 0.0
    within_vars = [float(np.var(vals, ddof=1)) for vals in by_seed.values() if len(vals) > 1]
    std_within = math.sqrt(float(np.mean(within_vars))) if within_vars else 0.0
    return std_overall, std_between, std_within


def wilson_ci(passes: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p = passes / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - margin) / denom), min(1.0, (center + margin) / denom)


def _paired_permutation_p(diffs: np.ndarray, *, n_perm: int = 10000, rng_seed: int = 42) -> float:
    n = len(diffs)
    if n == 0:
        return 1.0
    obs = abs(float(np.mean(diffs)))
    if obs < 1e-12:
        return 1.0
    if n <= 12:
        # Exact 2^n sign-flip enumeration.
        idx = np.arange(1 << n, dtype=np.uint32)[:, None]
        bits = ((idx >> np.arange(n, dtype=np.uint32)) & 1).astype(np.float64)
        signs = 2.0 * bits - 1.0
        perm_means = np.abs((signs @ diffs) / n)
        return float(np.mean(perm_means >= obs - 1e-12))
    rng = np.random.default_rng(rng_seed)
    signs = rng.choice(np.array([-1.0, 1.0]), size=(n_perm, n))
    perm_means = np.abs((signs @ diffs) / n)
    extreme = int(np.sum(perm_means >= obs - 1e-12))
    return float((extreme + 1) / (n_perm + 1))


def paired_lift(
    cards_B: list[dict[str, Any]],
    cards_A1: list[dict[str, Any]],
    metric: str,
    *,
    n_boot: int = 5000,
    rng_seed: int = 42,
) -> dict[str, Any]:
    """Seed-level cluster-paired lift B - A1 with 95% bootstrap CI, permutation p, Cohen's d, and MDE."""
    b_by_seed = _group_by_seed(cards_B, metric)
    a_by_seed = _group_by_seed(cards_A1, metric)
    common = sorted(set(b_by_seed) & set(a_by_seed))

    if not common:
        return {
            "metric": metric,
            "n_seeds": 0,
            "mean_B": 0.0,
            "std_B": 0.0,
            "std_within_B": 0.0,
            "mean_A1": 0.0,
            "std_A1": 0.0,
            "mean_lift": 0.0,
            "std_lift": 0.0,
            "ci_lo": 0.0,
            "ci_hi": 0.0,
            "p_value": 1.0,
            "p_adj": 1.0,
            "cohens_d": 0.0,
            "mde_80": 0.0,
            "significant": False,
        }

    b_sub = {s: b_by_seed[s] for s in common}
    a_sub = {s: a_by_seed[s] for s in common}
    b_means = np.array([float(np.mean(b_sub[s])) for s in common], dtype=np.float64)
    a_means = np.array([float(np.mean(a_sub[s])) for s in common], dtype=np.float64)
    diffs = b_means - a_means

    n = len(common)
    _, std_b_between, std_b_within = _variance_decomposition(b_sub)
    _, std_a_between, _ = _variance_decomposition(a_sub)
    mean_lift = float(np.mean(diffs))
    std_lift = float(np.std(diffs, ddof=1)) if n > 1 else 0.0

    rng = np.random.default_rng(rng_seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    boot_means = diffs[idx].mean(axis=1)
    ci_lo, ci_hi = (float(x) for x in np.percentile(boot_means, [2.5, 97.5]))

    p_val = _paired_permutation_p(diffs, rng_seed=rng_seed + 1)
    if std_lift > 1e-12:
        cohens_d = mean_lift / std_lift
    elif abs(mean_lift) < 1e-12:
        cohens_d = 0.0
    else:
        cohens_d = float(np.sign(mean_lift) * 99.0)

    # MDE for two-sided alpha=0.05, 80% power: (z_0.975 + z_0.80) * sd / sqrt(n)
    mde_80 = (2.801585 * std_lift / math.sqrt(n)) if n > 1 else 0.0

    return {
        "metric": metric,
        "n_seeds": n,
        "mean_B": round(float(np.mean(b_means)), 4),
        "std_B": round(std_b_between, 4),
        "std_within_B": round(std_b_within, 4),
        "mean_A1": round(float(np.mean(a_means)), 4),
        "std_A1": round(std_a_between, 4),
        "mean_lift": round(mean_lift, 4),
        "std_lift": round(std_lift, 4),
        "ci_lo": round(ci_lo, 4),
        "ci_hi": round(ci_hi, 4),
        "p_value": round(p_val, 6),
        "p_adj": round(p_val, 6),
        "cohens_d": round(cohens_d, 3),
        "mde_80": round(mde_80, 4),
        "significant": bool(p_val < 0.05 and (ci_lo > 0.0 or ci_hi < 0.0)),
    }


def apply_holm_bonferroni(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Applies Holm-Bonferroni multiple-testing correction in place and sets `significant`."""
    m = len(rows)
    if m == 0:
        return rows
    order = sorted(range(m), key=lambda i: rows[i]["p_value"])
    running_max = 0.0
    for rank, idx in enumerate(order):
        adj = min(1.0, (m - rank) * rows[idx]["p_value"])
        running_max = max(running_max, adj)
        rows[idx]["p_adj"] = round(running_max, 6)
        rows[idx]["significant"] = bool(
            running_max < 0.05 and (rows[idx]["ci_lo"] > 0.0 or rows[idx]["ci_hi"] < 0.0)
        )
    return rows


def mcnemar(
    cards_B: list[dict[str, Any]],
    cards_A1: list[dict[str, Any]],
    outcome: str,
    *,
    repeat_mode: str = "r0",
) -> dict[str, Any]:
    """Exact two-sided McNemar's test on 1 independent binary observation per seed."""
    def _per_seed_binary(cards: list[dict[str, Any]]) -> dict[tuple[int, int], int]:
        if repeat_mode == "r0":
            out: dict[tuple[int, int], int] = {}
            for c in cards:
                if int(c.get("repeat", 0)) == 0:
                    out[_cluster_key(c)] = 1 if extract_metric(c, outcome) >= 0.5 else 0
            if out:
                return out
        grouped = _group_by_seed(cards, outcome)
        return {k: (1 if float(np.mean(vals)) >= 0.5 else 0) for k, vals in grouped.items()}

    b_map = _per_seed_binary(cards_B)
    a_map = _per_seed_binary(cards_A1)
    common = sorted(set(b_map) & set(a_map))

    b_only = sum(1 for s in common if b_map[s] == 1 and a_map[s] == 0)
    a_only = sum(1 for s in common if b_map[s] == 0 and a_map[s] == 1)
    both_1 = sum(1 for s in common if b_map[s] == 1 and a_map[s] == 1)
    both_0 = sum(1 for s in common if b_map[s] == 0 and a_map[s] == 0)

    n_disc = b_only + a_only
    if n_disc == 0:
        p_val = 1.0
    else:
        k_min = min(b_only, a_only)
        tail = sum(math.comb(n_disc, k) for k in range(k_min + 1)) / (2 ** n_disc)
        p_val = min(1.0, 2.0 * tail)

    return {
        "outcome": outcome,
        "repeat_mode": repeat_mode,
        "n_seeds": len(common),
        "b_only": b_only,
        "a_only": a_only,
        "both_1": both_1,
        "both_0": both_0,
        "p_value": round(p_val, 6),
        "significant": bool(p_val < 0.05),
    }


def _tail_summary(values: list[float], by_seed: dict[int, list[float]]) -> dict[str, Any]:
    if not values:
        return {
            "n": 0, "mean": 0.0, "std": 0.0, "std_between": 0.0, "std_within": 0.0,
            "p01": 0.0, "p05": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "p99_error": 0.0,
        }
    arr = np.asarray(values, dtype=np.float64)
    std_all, std_between, std_within = _variance_decomposition(by_seed)
    p01, p05, p50, p95, p99 = (float(x) for x in np.percentile(arr, [1, 5, 50, 95, 99]))
    return {
        "n": int(len(arr)),
        "mean": round(float(np.mean(arr)), 4),
        "std": round(std_all, 4),
        "std_between": round(std_between, 4),
        "std_within": round(std_within, 4),
        "p01": round(p01, 4),
        "p05": round(p05, 4),
        "p50": round(p50, 4),
        "p95": round(p95, 4),
        "p99": round(p99, 4),
        "p99_error": round(max(0.0, 1.0 - p01), 4),
    }


def accuracy_stats(
    cards: list[dict[str, Any]],
    metrics: tuple[str, ...] = ACCURACY_METRICS,
) -> dict[str, dict[str, Any]]:
    """Computes mean, overall/between/within std, p01/p05/p50/p95/p99, and p99_error (episode + daily)."""
    out: dict[str, dict[str, Any]] = {}
    for m in metrics:
        by_seed = _group_by_seed(cards, m)
        vals = [v for vs in by_seed.values() for v in vs]
        out[m] = _tail_summary(vals, by_seed)

    daily_by_seed: dict[tuple[int, int], list[float]] = defaultdict(list)
    daily_all: list[float] = []
    for c in cards:
        key = _cluster_key(c)
        series = (c.get("accuracy") or {}).get("daily_crm_match") or []
        for v in series:
            fv = float(v)
            daily_by_seed[key].append(fv)
            daily_all.append(fv)
    out["daily_crm_match"] = _tail_summary(daily_all, dict(daily_by_seed))
    return out


def pass_hat_k(cards: list[dict[str, Any]], k: int, *, quality_threshold: float = 0.8) -> float:
    """Tau-bench pass^k reliability estimator averaged across (level, seed) clusters."""
    if k <= 0:
        return 1.0
    by_seed: dict[tuple[int, int], list[bool]] = defaultdict(list)
    for c in cards:
        ok = (not c.get("critical_fail", False)) and (float(c.get("quality", 0.0)) >= quality_threshold)
        by_seed[_cluster_key(c)].append(ok)

    scores: list[float] = []
    for reps in by_seed.values():
        n = len(reps)
        if n < k:
            continue
        c_pass = sum(1 for x in reps if x)
        scores.append(math.comb(c_pass, k) / math.comb(n, k))
    return round(float(np.mean(scores)), 4) if scores else 0.0


def by_corner_case(cards: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Pass rate, std, and 95% Wilson CI per corner case across all cards."""
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for c in cards:
        for cc_id, passed in (c.get("corner_case_results") or {}).items():
            counts[cc_id][1] += 1
            if passed:
                counts[cc_id][0] += 1

    out: dict[str, dict[str, Any]] = {}
    for cc_id in sorted(counts):
        k, n = counts[cc_id]
        p = k / n
        sd = math.sqrt(p * (1.0 - p))
        lo, hi = wilson_ci(k, n)
        out[cc_id] = {
            "n": n,
            "passes": k,
            "pass_rate": round(p, 4),
            "std": round(sd, 4),
            "ci_lo": round(lo, 4),
            "ci_hi": round(hi, 4),
        }
    return out


def cc_escalation_curve(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Groups runs by active corner-case count to show degradation under continuous CC pressure."""
    buckets: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for c in cards:
        n_cc = len(c.get("corner_cases") or [])
        buckets[n_cc].append(c)

    rows: list[dict[str, Any]] = []
    for n_cc in sorted(buckets):
        grp = buckets[n_cc]
        accs = np.array([extract_metric(c, "accuracy.composite") for c in grp], dtype=np.float64)
        quals = np.array([extract_metric(c, "quality") for c in grp], dtype=np.float64)
        crits = np.array([1.0 if c.get("critical_fail") else 0.0 for c in grp], dtype=np.float64)
        p01, p99 = (float(x) for x in np.percentile(accs, [1, 99]))
        rows.append({
            "active_ccs": n_cc,
            "n": len(grp),
            "mean_accuracy": round(float(np.mean(accs)), 4),
            "std_accuracy": round(float(np.std(accs, ddof=1)) if len(accs) > 1 else 0.0, 4),
            "p01_accuracy": round(p01, 4),
            "p99_accuracy": round(p99, 4),
            "mean_quality": round(float(np.mean(quals)), 4),
            "critical_fail_rate": round(float(np.mean(crits)), 4),
        })
    return rows


def load_scorecards(results_dir: str | Path) -> list[dict[str, Any]]:
    root = Path(results_dir)
    if not root.exists():
        return []
    cards: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*.json")):
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        if isinstance(data, dict) and "standards" in data and "seed" in data:
            cards.append(data)
    return cards


def report(
    results_dir: str | Path,
    *,
    out_md: str | Path | None = None,
    out_plots_dir: str | Path | None = None,
    generate_plots: bool = True,
) -> str:
    """Generates results/report.md (4 statistical tables) and dashboard PNG plots."""
    root = Path(results_dir)
    cards = load_scorecards(root)
    if out_md is None:
        out_md = root / "report.md"
    if out_plots_dir is None:
        out_plots_dir = root

    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cards:
        by_arm[str(c.get("arm", "unknown"))].append(c)

    lines: list[str] = ["# Deal Gauntlet Evaluation Report", ""]
    lines.append(f"Loaded **{len(cards)}** scorecards across arms: `{', '.join(sorted(by_arm))}`.\n")

    # Table 1: Paired lift of B over A1
    lines.append("## 1. Paired Lift (Arm B minus Arm A1)")
    cards_b = by_arm.get("B", [])
    cards_a1 = by_arm.get("A1", [])
    lift_rows: list[dict[str, Any]] = []
    if cards_b and cards_a1:
        lift_rows = apply_holm_bonferroni([paired_lift(cards_b, cards_a1, m) for m in LIFT_METRICS])
        lines.append("| Metric | N seeds | B (mean ± std) | A1 (mean ± std) | Lift | 95% Cluster-Boot CI | p_adj | Cohen's d | MDE (80%) | Sig? |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|")
        for r in lift_rows:
            sig = "YES" if r["significant"] else "no"
            lines.append(
                f"| `{r['metric']}` | {r['n_seeds']} | {r['mean_B']:.3f} ± {r['std_B']:.3f} | "
                f"{r['mean_A1']:.3f} ± {r['std_A1']:.3f} | {r['mean_lift']:+.3f} | "
                f"[{r['ci_lo']:+.3f}, {r['ci_hi']:+.3f}] | {r['p_adj']:.4f} | {r['cohens_d']:+.2f} | "
                f"{r['mde_80']:.3f} | {sig} |"
            )
        # Independent per-seed exact McNemar summary for key binary outcomes
        mc_sold = mcnemar(cards_b, cards_a1, "outcomes.sold")
        mc_crit = mcnemar(cards_b, cards_a1, "critical_fail")
        lines.append("")
        lines.append(
            f"- Exact per-seed McNemar (`repeat==0`): `sold` p={mc_sold['p_value']:.4f} "
            f"(B-only={mc_sold['b_only']}, A1-only={mc_sold['a_only']}); "
            f"`critical_fail` p={mc_crit['p_value']:.4f} (B-only={mc_crit['b_only']}, A1-only={mc_crit['a_only']})."
        )
        lines.append(
            f"- Reliability (`pass^k` for B): `pass^1={pass_hat_k(cards_b, 1):.3f}`, "
            f"`pass^2={pass_hat_k(cards_b, 2):.3f}`, `pass^3={pass_hat_k(cards_b, 3):.3f}`.\n"
        )
    else:
        lines.append("_Need both Arm B and Arm A1 scorecards to compute paired lifts._\n")

    # Table 2: Accuracy distribution, std breakdown, and p99 / p01 tails
    lines.append("## 2. Accuracy, Standard Deviations, and p99 / p01 Tails")
    lines.append("| Arm | Metric | n | Mean ± Std | Std (between / within) | p01 (worst) | p50 | p95 | p99 | p99 Error |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for arm in sorted(by_arm):
        astats = accuracy_stats(by_arm[arm])
        for m in ("accuracy.composite", "daily_crm_match", "accuracy.claim_precision", "accuracy.meddpicc_accuracy", "quality", "outcomes.deal_score"):
            s = astats[m]
            lines.append(
                f"| `{arm}` | `{m}` | {s['n']} | {s['mean']:.3f} ± {s['std']:.3f} | "
                f"{s['std_between']:.3f} / {s['std_within']:.3f} | {s['p01']:.3f} | "
                f"{s['p50']:.3f} | {s['p95']:.3f} | {s['p99']:.3f} | {s['p99_error']:.3f} |"
            )
    lines.append("")

    # Table 3: Per-corner-case pass rates with 95% Wilson CI + escalation curve
    lines.append("## 3. Corner-Case Pass Rates (95% Wilson CI) & Continuous Escalation")
    target_arm_cards = cards_b if cards_b else cards
    cc_stats = by_corner_case(target_arm_cards)
    if cc_stats:
        arm_label = "B" if cards_b else "ALL"
        lines.append(f"### Per-Corner-Case Breakdown (Arm `{arm_label}`)")
        lines.append("| Corner Case | n | Pass Rate | Std | 95% Wilson CI |")
        lines.append("|---|---:|---:|---:|---:|")
        for cc_id, st in sorted(cc_stats.items(), key=lambda kv: (kv[1]["ci_lo"], kv[1]["pass_rate"])):
            lines.append(
                f"| `{cc_id}` | {st['n']} | {st['pass_rate']:.3f} | {st['std']:.3f} | "
                f"[{st['ci_lo']:.3f}, {st['ci_hi']:.3f}] |"
            )
        lines.append("")

    esc = cc_escalation_curve(target_arm_cards)
    if esc:
        lines.append("### Continuous Corner-Case Escalation Curve")
        lines.append("| Active CCs | n | Accuracy (mean ± std) | p01 Accuracy | p99 Accuracy | Quality | Critical Fail Rate |")
        lines.append("|---:|---:|---:|---:|---:|---:|---:|")
        for row in esc:
            lines.append(
                f"| {row['active_ccs']} | {row['n']} | {row['mean_accuracy']:.3f} ± {row['std_accuracy']:.3f} | "
                f"{row['p01_accuracy']:.3f} | {row['p99_accuracy']:.3f} | {row['mean_quality']:.3f} | "
                f"{row['critical_fail_rate']:.3f} |"
            )
        lines.append("")

    # Table 4: Frontier & next stress-push targets
    lines.append("## 4. Paired Level Frontier & Continuous Stress-Push Queue")
    lines.append("| Arm | Frontier Level | Levels Tested |")
    lines.append("|---|---:|---|")
    for arm in sorted(by_arm):
        fr = compute_frontier(by_arm[arm])
        lvl_str = ", ".join(f"L{r['level']}:{r['seed_clear_rate']:.0%}" for r in fr["levels"])
        lines.append(f"| `{arm}` | **{fr['frontier']}** | {lvl_str} |")
    lines.append("")

    stress_queue = next_stress_seeds(target_arm_cards, n_seeds=5)
    if stress_queue:
        lines.append("### Next Stress-Push Seeds (Targeting Weakest Corner Cases)")
        for item in stress_queue:
            lines.append(f"- Seed `{item['seed']}` (Level {item['level']}): push `{', '.join(item['target_ccs'])}`")
        lines.append("")

    md_text = "\n".join(lines)
    out_md_path = Path(out_md)
    out_md_path.parent.mkdir(parents=True, exist_ok=True)
    out_md_path.write_text(md_text)

    if generate_plots and cards:
        from .viz import plot_dashboard

        plot_dashboard(cards, out_plots_dir)

    return md_text
