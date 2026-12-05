"""results/lift.png: one row per model, the mean paired lift of B over A1 with
its 95% cluster-bootstrap CI, significance markers (* p_adj < 0.05), and
mean ± std plus p01/p99 annotations. One matplotlib figure, labelled axes."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

INK, PINK, PAPER, PLUM, SIGNAL = "#0c030e", "#fa08a0", "#fff2f9", "#5c0a3e", "#36e6ff"


def draw_lift(summary: dict, path: Path) -> None:
    lifts = summary.get("lifts", [])
    metrics = summary.get("lift_metrics", [])
    labels = summary.get("labels", {})
    rows = lifts or [{"model": "(no B runs yet)", "memory": "", "metrics": {}}]
    fig, axes = plt.subplots(1, len(metrics), figsize=(3.4 * len(metrics), 1.9 + 1.0 * len(rows)), sharey=True)
    fig.patch.set_facecolor(PAPER)
    ys = list(range(len(rows)))[::-1]
    for ax, m in zip(axes, metrics):
        ax.set_facecolor("white")
        ax.axvline(0, color=INK, lw=1.5)
        span = [(0.0, 0.0)]
        for y, row in zip(ys, rows):
            r = row["metrics"].get(m, {})
            if not r or r.get("n_seeds", 0) == 0:
                ax.text(0, y, "n/a", ha="center", va="center", color=PLUM, fontsize=8)
                continue
            lo, hi, mu = r["ci_lo"], r["ci_hi"], r["mean_lift"]
            ax.errorbar([mu], [y], xerr=[[mu - lo], [hi - mu]], fmt="s", color=PINK, ecolor=INK,
                        elinewidth=2, capsize=4, markersize=8, markeredgecolor=INK)
            star = " *" if r.get("significant") else ""
            arm = summary["arms"].get(row["arm"], {})
            d = arm.get("metrics", {}).get(m) or {}
            ann = f"{mu:+.3f}{star}  B {r['mean_b']:.2f}±{r['std_b']:.2f}"
            if d:
                ann += f"\np01 {d['p01']:.2f}  p99 {d['p99']:.2f}"
            ax.annotate(ann, (hi, y), xytext=(6, 0), textcoords="offset points", ha="left", va="center",
                        fontsize=6.5, color=INK, annotation_clip=False)
            span.append((lo, hi))
        ax.set_title(labels.get(m, m), fontsize=10, color=INK, loc="left")
        ax.set_xlabel("paired lift B − A1", fontsize=8)
        ax.tick_params(labelsize=8, colors=INK)
        for sp in ax.spines.values():
            sp.set_color(INK)
        ax.set_ylim(-0.7, len(rows) - 0.3)
        lo_all, hi_all = min(s[0] for s in span), max(s[1] for s in span)
        width = max(hi_all - lo_all, 0.1)
        ax.set_xlim(lo_all - 0.15 * width, hi_all + 0.9 * width)
    axes[0].set_yticks(ys)
    axes[0].set_yticklabels([f"{r['model']}\n{r['memory']}" for r in rows], fontsize=8)
    axes[0].set_ylabel("model / memory", fontsize=8)
    fig.suptitle("Paired lift of the model (B) over the scripted baseline (A1): 95% cluster-bootstrap CI, * p_adj < 0.05",
                 fontsize=10, color=INK, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)
