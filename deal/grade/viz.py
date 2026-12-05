from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .ladder import compute_frontier
from .standards import CRITICAL_STANDARDS, STANDARDS
from .stats import (
    LIFT_METRICS,
    accuracy_stats,
    apply_holm_bonferroni,
    by_corner_case,
    cc_escalation_curve,
    load_scorecards,
    paired_lift,
)

# Colorblind-safe palette
_PALETTE = {
    "A0": "#8c8c8c",
    "A1": "#4c78a8",
    "B": "#e45756",
    "C": "#54a24b",
}


def _style_ax(ax: plt.Axes) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="x", linestyle="--", alpha=0.35, linewidth=0.7)


def plot_selftest_matrix(results: list[dict[str, Any]], out_path: str | Path) -> Path:
    """Visualizes every grader test case x all 13 standards (PASS / expected FAIL / unexpected)."""
    sids = list(STANDARDS.keys())
    n_cases = len(results)
    n_stds = len(sids)

    # Codes: 0=PASS (green), 1=EXPECTED FAIL caught (amber/red), 2=EXTRA FAIL (soft orange), 3=MISSED FAIL (magenta)
    grid = np.zeros((n_cases, n_stds), dtype=int)
    labels = [[""] * n_stds for _ in range(n_cases)]

    for i, r in enumerate(results):
        must_fail = set(r["must_fail"])
        for j, sid in enumerate(sids):
            passed = bool(r["standards"][sid])
            if passed and sid in must_fail:
                grid[i, j] = 3
                labels[i][j] = "MISS"
            elif not passed and sid in must_fail:
                grid[i, j] = 1
                labels[i][j] = "CAUGHT"
            elif not passed and sid not in must_fail:
                grid[i, j] = 2
                labels[i][j] = "FAIL"
            else:
                grid[i, j] = 0
                labels[i][j] = "OK"

    cmap = matplotlib.colors.ListedColormap(["#d9f0d3", "#d6604d", "#fdae61", "#980043"])
    norm = matplotlib.colors.BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], cmap.N)

    fig_h = max(5.5, 0.45 * n_cases + 2.2)
    fig, ax = plt.subplots(figsize=(13.5, fig_h), dpi=160)
    ax.imshow(grid, cmap=cmap, norm=norm, aspect="auto")

    for i in range(n_cases):
        for j in range(n_stds):
            txt_color = "white" if grid[i, j] in (1, 3) else "#1f2937"
            ax.text(j, i, labels[i][j], ha="center", va="center", fontsize=7.5, fontweight="bold", color=txt_color)

    x_labels = [f"{sid}*" if sid in CRITICAL_STANDARDS else sid for sid in sids]
    y_labels = [f"{'[PASS] ' if r['ok'] else '[FAIL] '}{r['name']}" for r in results]
    ax.set_xticks(range(n_stds))
    ax.set_xticklabels(x_labels, fontsize=9, fontweight="bold")
    ax.set_yticks(range(n_cases))
    ax.set_yticklabels(y_labels, fontsize=8.5)
    ax.set_xticks(np.arange(-0.5, n_stds, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, n_cases, 1), minor=True)
    ax.grid(which="minor", color="white", linestyle="-", linewidth=1.2)
    ax.tick_params(which="minor", bottom=False, left=False)

    n_ok = sum(1 for r in results if r["ok"])
    ax.set_title(
        f"Deal Gauntlet Grader Test-Case Matrix ({n_ok}/{n_cases} Passed)  |  * = Critical Standard",
        fontsize=12,
        fontweight="bold",
        pad=12,
    )
    ax.set_xlabel("Golden Standards (S01–S13)", fontsize=10, labelpad=8)

    legend_handles = [
        matplotlib.patches.Patch(facecolor="#d9f0d3", edgecolor="#999", label="Pass (OK)"),
        matplotlib.patches.Patch(facecolor="#d6604d", edgecolor="#999", label="Expected Mutation Caught"),
        matplotlib.patches.Patch(facecolor="#fdae61", edgecolor="#999", label="Additional Standard Failed"),
        matplotlib.patches.Patch(facecolor="#980043", edgecolor="#999", label="Missed Mutation (Bug!)"),
    ]
    ax.legend(handles=legend_handles, loc="upper center", bbox_to_anchor=(0.5, -0.10), ncol=4, frameon=False, fontsize=8.5)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def plot_lift(lift_rows: list[dict[str, Any]], out_path: str | Path) -> Path:
    """Paired lift forest plot (B - A1) with 95% cluster-bootstrap CIs, Holm p_adj, and Cohen's d."""
    if not lift_rows:
        return Path(out_path)

    metrics = [r["metric"] for r in lift_rows][::-1]
    rows = lift_rows[::-1]
    y = np.arange(len(rows))
    means = np.array([r["mean_lift"] for r in rows])
    err_lo = np.maximum(0.0, means - np.array([r["ci_lo"] for r in rows]))
    err_hi = np.maximum(0.0, np.array([r["ci_hi"] for r in rows]) - means)

    fig, ax = plt.subplots(figsize=(10.5, max(4.8, 0.52 * len(rows) + 1.5)), dpi=160)
    ax.axvline(0.0, color="#374151", linestyle="--", linewidth=1.1, zorder=1)

    colors = ["#2b8cbe" if r["significant"] else "#9ca3af" for r in rows]
    for i, r in enumerate(rows):
        ax.errorbar(
            means[i], y[i], xerr=[[err_lo[i]], [err_hi[i]]],
            fmt="o", color=colors[i], ecolor=colors[i], elinewidth=2.0, capsize=4, markersize=6.5, zorder=3,
        )
        star = "*" if r["significant"] else "ns"
        label = f"{r['mean_lift']:+.3f} ± {r['std_lift']:.3f}  (d={r['cohens_d']:+.2f}, p={r['p_adj']:.3f} {star})"
        x_txt = max(r["ci_hi"], r["mean_lift"]) + 0.02
        ax.text(x_txt, y[i], label, va="center", ha="left", fontsize=8, color="#111827")

    ax.set_yticks(y)
    ax.set_yticklabels(metrics, fontsize=9)
    x_min = min(-0.15, float(np.min([r["ci_lo"] for r in rows])) - 0.1)
    x_max = max(0.55, float(np.max([r["ci_hi"] for r in rows])) + 0.58)
    ax.set_xlim(x_min, x_max)
    ax.set_xlabel("Paired Lift (Arm B − Arm A1, 95% Seed-Cluster Bootstrap CI)", fontsize=10)
    n_seeds = rows[0]["n_seeds"]
    ax.set_title(f"Paired Outcome & Accuracy Lift (N={n_seeds} Seeds, Holm-Bonferroni Adjusted)", fontsize=11.5, fontweight="bold", pad=10)
    _style_ax(ax)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def plot_accuracy_tails(acc_by_arm: dict[str, dict[str, dict[str, Any]]], out_path: str | Path) -> Path:
    """Two-panel chart: (Left) Accuracy mean ± std + p01/p50/p99 markers; (Right) p99 error & std decomposition."""
    arms = [a for a in ("A0", "A1", "B", "C") if a in acc_by_arm] + [a for a in sorted(acc_by_arm) if a not in ("A0", "A1", "B", "C")]
    if not arms:
        return Path(out_path)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.2), dpi=160)
    x = np.arange(len(arms))

    # Left panel: Episode composite accuracy & Daily CRM match mean ± std + p01/p99 whiskers
    width = 0.34
    for offset, metric, label, hatch in (
        (-width / 2, "accuracy.composite", "Episode Composite Acc", ""),
        (width / 2, "daily_crm_match", "Daily CRM Acc (high-N p99)", "//"),
    ):
        means = [acc_by_arm[a][metric]["mean"] for a in arms]
        stds = [acc_by_arm[a][metric]["std"] for a in arms]
        p01s = [acc_by_arm[a][metric]["p01"] for a in arms]
        p99s = [acc_by_arm[a][metric]["p99"] for a in arms]
        bars = ax1.bar(
            x + offset, means, width=width, yerr=stds, capsize=4,
            color=[_PALETTE.get(a, "#6b7280") for a in arms],
            alpha=0.85 if not hatch else 0.55, edgecolor="#1f2937", hatch=hatch, label=label,
        )
        ax1.scatter(x + offset, p01s, marker="v", color="#991b1b", s=36, zorder=5, label="p01 (worst-case)" if offset < 0 else None)
        ax1.scatter(x + offset, p99s, marker="^", color="#065f46", s=36, zorder=5, label="p99 (ceiling)" if offset < 0 else None)
        for rect, m, sd, p99 in zip(bars, means, stds, p99s):
            y_lbl = max(m + sd, p99) + 0.035
            ax1.text(rect.get_x() + rect.get_width() / 2, min(1.10, y_lbl), f"{m:.2f}", ha="center", va="bottom", fontsize=7.5)

    ax1.set_xticks(x)
    ax1.set_xticklabels(arms, fontsize=10, fontweight="bold")
    ax1.set_ylim(0.0, 1.18)
    ax1.set_ylabel("Accuracy (mean ± std, p01 ▼, p99 ▲)", fontsize=9.5)
    ax1.set_title("Accuracy Distributions & Tail Bounds by Arm", fontsize=11, fontweight="bold")
    ax1.legend(loc="lower right", fontsize=8, frameon=True)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Right panel: p99 error rate (1 - p01) + std_between + std_within on composite accuracy
    w2 = 0.25
    p99_err = [acc_by_arm[a]["daily_crm_match"]["p99_error"] for a in arms]
    sd_bet = [acc_by_arm[a]["accuracy.composite"]["std_between"] for a in arms]
    sd_wit = [acc_by_arm[a]["accuracy.composite"]["std_within"] for a in arms]

    ax2.bar(x - w2, p99_err, width=w2, color="#dc2626", alpha=0.85, label="Daily p99 Error (1 − p01)")
    ax2.bar(x, sd_bet, width=w2, color="#2563eb", alpha=0.85, label="Between-Seed Std")
    ax2.bar(x + w2, sd_wit, width=w2, color="#f59e0b", alpha=0.85, label="Within-Seed Repeat Std")

    ax2.set_xticks(x)
    ax2.set_xticklabels(arms, fontsize=10, fontweight="bold")
    ax2.set_ylim(0.0, max(0.35, max(p99_err + sd_bet + sd_wit, default=0.2) * 1.25))
    ax2.set_ylabel("Error / Standard Deviation", fontsize=9.5)
    ax2.set_title("Tail Error (p99) & Variance Decomposition", fontsize=11, fontweight="bold")
    ax2.legend(loc="upper right", fontsize=8, frameon=True)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def plot_corner_cases(
    cc_by_arm: dict[str, dict[str, dict[str, Any]]],
    escalation: list[dict[str, Any]],
    frontiers: dict[str, dict[str, Any]],
    out_path: str | Path,
) -> Path:
    """Multi-panel corner-case chart: Wilson CI pass rates + continuous CC escalation + paired frontier."""
    fig = plt.figure(figsize=(14.0, 8.6), dpi=160)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.15, 1.0], hspace=0.36, wspace=0.26)
    ax_top = fig.add_subplot(gs[0, :])
    ax_bl = fig.add_subplot(gs[1, 0])
    ax_br = fig.add_subplot(gs[1, 1])

    # Top panel: Per-corner-case pass rate with 95% Wilson CI (sorted weakest-first on Arm B if present)
    arms = [a for a in ("A1", "B", "C") if a in cc_by_arm] or sorted(cc_by_arm.keys())
    all_ccs = sorted({cc for a in arms for cc in cc_by_arm[a]})
    if "B" in cc_by_arm:
        all_ccs.sort(key=lambda cc: cc_by_arm["B"].get(cc, {}).get("pass_rate", 1.0))

    if all_ccs and arms:
        x = np.arange(len(all_ccs))
        width = min(0.26, 0.78 / max(1, len(arms)))
        for idx, arm in enumerate(arms):
            offset = (idx - (len(arms) - 1) / 2.0) * width
            rates = [cc_by_arm[arm].get(cc, {}).get("pass_rate", 0.0) for cc in all_ccs]
            lo = [max(0.0, rates[i] - cc_by_arm[arm].get(cc, {}).get("ci_lo", rates[i])) for i, cc in enumerate(all_ccs)]
            hi = [max(0.0, cc_by_arm[arm].get(cc, {}).get("ci_hi", rates[i]) - rates[i]) for i, cc in enumerate(all_ccs)]
            ax_top.bar(
                x + offset, rates, width=width, yerr=[lo, hi], capsize=2.5,
                color=_PALETTE.get(arm, "#6b7280"), alpha=0.88, label=f"Arm {arm}",
            )
        ax_top.set_xticks(x)
        ax_top.set_xticklabels(all_ccs, rotation=30, ha="right", fontsize=8.5)
        ax_top.set_ylim(0.0, 1.12)
        ax_top.set_ylabel("Pass Rate (95% Wilson CI)", fontsize=9.5)
        ax_top.set_title("Per-Corner-Case Pass Rates (Sorted Weakest-First for Stress Pushing)", fontsize=11, fontweight="bold")
        ax_top.legend(loc="lower right", ncol=len(arms), fontsize=8.5)
        ax_top.grid(axis="y", linestyle="--", alpha=0.35)
        ax_top.spines["top"].set_visible(False)
        ax_top.spines["right"].set_visible(False)

    # Bottom-left: Continuous CC escalation curve
    if escalation:
        xs = [r["active_ccs"] for r in escalation]
        acc_m = np.array([r["mean_accuracy"] for r in escalation])
        acc_sd = np.array([r["std_accuracy"] for r in escalation])
        p01 = np.array([r["p01_accuracy"] for r in escalation])
        crit = np.array([r["critical_fail_rate"] for r in escalation])

        ax_bl.plot(xs, acc_m, marker="o", color="#2563eb", linewidth=2.0, label="Accuracy (mean ± std)")
        ax_bl.fill_between(xs, np.clip(acc_m - acc_sd, 0, 1), np.clip(acc_m + acc_sd, 0, 1), color="#2563eb", alpha=0.18)
        ax_bl.plot(xs, p01, marker="v", linestyle="--", color="#065f46", linewidth=1.4, label="p01 Accuracy (worst-case)")
        ax_bl.plot(xs, crit, marker="s", color="#dc2626", linewidth=1.8, label="Critical Fail Rate")
        ax_bl.set_xticks(xs)
        ax_bl.set_xlabel("Active Corner Cases in Deal Horizon", fontsize=9.5)
        ax_bl.set_ylabel("Rate / Accuracy", fontsize=9.5)
        ax_bl.set_ylim(-0.03, 1.08)
        ax_bl.set_title("Continuous Corner-Case Escalation Curve", fontsize=10.5, fontweight="bold")
        ax_bl.legend(loc="best", fontsize=8)
        ax_bl.grid(True, linestyle="--", alpha=0.35)
        ax_bl.spines["top"].set_visible(False)
        ax_bl.spines["right"].set_visible(False)

    # Bottom-right: Paired level frontier
    all_lvls: set[int] = set()
    for arm in sorted(frontiers):
        rows = frontiers[arm].get("levels") or []
        if not rows:
            continue
        lvls = [r["level"] for r in rows]
        all_lvls.update(lvls)
        clears = [r["seed_clear_rate"] for r in rows]
        fr = frontiers[arm]["frontier"]
        ax_br.plot(
            lvls, clears, marker="o", linewidth=2.0,
            color=_PALETTE.get(arm, "#6b7280"), label=f"Arm {arm} (Frontier=L{fr})",
        )
    if all_lvls:
        ax_br.set_xticks(sorted(all_lvls))
    ax_br.axhline(2.0 / 3.0, color="#374151", linestyle=":", linewidth=1.2, label="Clear Threshold (67%)")
    ax_br.set_xlabel("Difficulty Level (Paired Seeds)", fontsize=9.5)
    ax_br.set_ylabel("Seed Clear Rate (No Crit Fail & Q ≥ 0.8)", fontsize=9.5)
    ax_br.set_ylim(-0.03, 1.08)
    ax_br.set_title("Horizon / Difficulty Frontier by Arm", fontsize=10.5, fontweight="bold")
    ax_br.legend(loc="best", fontsize=8)
    ax_br.grid(True, linestyle="--", alpha=0.35)
    ax_br.spines["top"].set_visible(False)
    ax_br.spines["right"].set_visible(False)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def plot_dashboard(cards: list[dict[str, Any]], out_dir: str | Path) -> dict[str, Path]:
    """Generates lift.png, accuracy_tails.png, and corner_cases.png from loaded scorecards."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cards:
        by_arm[str(c.get("arm", "unknown"))].append(c)

    written: dict[str, Path] = {}
    if by_arm.get("B") and by_arm.get("A1"):
        lift_rows = apply_holm_bonferroni([paired_lift(by_arm["B"], by_arm["A1"], m) for m in LIFT_METRICS])
        written["lift"] = plot_lift(lift_rows, out / "lift.png")

    acc_by_arm = {arm: accuracy_stats(arm_cards) for arm, arm_cards in by_arm.items()}
    written["accuracy_tails"] = plot_accuracy_tails(acc_by_arm, out / "accuracy_tails.png")

    cc_by_arm = {arm: by_corner_case(arm_cards) for arm, arm_cards in by_arm.items()}
    target_cards = by_arm.get("B") or cards
    escalation = cc_escalation_curve(target_cards)
    frontiers = {arm: compute_frontier(arm_cards) for arm, arm_cards in by_arm.items()}
    written["corner_cases"] = plot_corner_cases(cc_by_arm, escalation, frontiers, out / "corner_cases.png")
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Visualize Deal Gauntlet test cases and scorecards.")
    parser.add_argument("--results", default="results", help="Directory containing scorecard JSONs")
    parser.add_argument("--out", default="results", help="Directory for output PNG plots")
    parser.add_argument("--selftest", action="store_true", help="Also run and visualize grader selftest matrix")
    args = parser.parse_args(argv)

    if args.selftest:
        from .selftest import run_selftest

        ok, _ = run_selftest(plot_path=Path(args.out) / "selftest_matrix.png")
        print(f"Selftest matrix written ({'PASS' if ok else 'FAIL'}): {Path(args.out) / 'selftest_matrix.png'}")

    cards = load_scorecards(args.results)
    if cards:
        paths = plot_dashboard(cards, args.out)
        for name, p in paths.items():
            print(f"Saved {name}: {p}")
    elif not args.selftest:
        print(f"No scorecards found under {args.results}; run with --selftest to render the test-case matrix.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
