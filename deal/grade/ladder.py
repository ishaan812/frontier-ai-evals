from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

LEVELS: tuple[int, ...] = (1, 3, 5, 7, 9)


def _wilson_lower(k: int, n: int, z: float = 1.959963984540054) -> float:
    if n == 0:
        return 0.0
    p = k / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - margin) / denom)


def compute_frontier(
    cards: list[dict[str, Any]],
    *,
    levels: tuple[int, ...] = LEVELS,
    quality_threshold: float = 0.8,
    min_repeat_pass_frac: float = 2.0 / 3.0,
) -> dict[str, Any]:
    """Fixed paired ladder: highest level where >= 2/3 of runs pass without critical fail and quality >= 0.8."""
    by_level: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for c in cards:
        by_level[int(c.get("level", 0))].append(c)

    level_rows: list[dict[str, Any]] = []
    frontier = 0
    ordered_levels = sorted(set(levels) | set(by_level.keys()))

    for lvl in ordered_levels:
        group = by_level.get(lvl, [])
        if not group:
            continue
        by_seed: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for c in group:
            by_seed[int(c["seed"])].append(c)

        seed_clears = 0
        run_clears = 0
        for scards in by_seed.values():
            passed_reps = sum(
                1 for c in scards if not c.get("critical_fail", False) and float(c.get("quality", 0.0)) >= quality_threshold
            )
            run_clears += passed_reps
            if passed_reps / len(scards) >= min_repeat_pass_frac - 1e-9:
                seed_clears += 1

        seed_clear_rate = seed_clears / len(by_seed)
        run_clear_rate = run_clears / len(group)
        cleared = seed_clear_rate >= min_repeat_pass_frac - 1e-9
        if cleared:
            frontier = max(frontier, lvl)

        level_rows.append({
            "level": lvl,
            "n_seeds": len(by_seed),
            "n_runs": len(group),
            "seed_clear_rate": round(seed_clear_rate, 4),
            "run_clear_rate": round(run_clear_rate, 4),
            "cleared": cleared,
        })

    return {"frontier": frontier, "levels": level_rows}


def next_stress_seeds(
    cards: list[dict[str, Any]],
    *,
    n_seeds: int = 10,
    base_seed: int = 200000,
    ccs_per_seed: int = 4,
    default_level: int = 7,
) -> list[dict[str, Any]]:
    """Ranks weakest / highest-variance CCs and emits deterministic stress-push seed specs."""
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [passes, total]
    max_level = 0
    for c in cards:
        max_level = max(max_level, int(c.get("level", 0)))
        for cc_id, passed in (c.get("corner_case_results") or {}).items():
            counts[cc_id][1] += 1
            if passed:
                counts[cc_id][0] += 1

    if not counts:
        return []

    ranked: list[tuple[float, float, float, str]] = []
    for cc_id, (k, n) in counts.items():
        p = k / n
        sd = math.sqrt(p * (1.0 - p))
        lb = _wilson_lower(k, n)
        # Prioritize lowest Wilson lower bound, then lowest pass rate, then highest variance.
        ranked.append((lb, p, -sd, cc_id))
    ranked.sort()

    weak_ccs = [cc_id for _, _, _, cc_id in ranked]
    push_level = min(9, max(default_level, max_level + 2))
    specs: list[dict[str, Any]] = []
    k_pick = min(ccs_per_seed, len(weak_ccs))

    for i in range(n_seeds):
        # Always anchor on the #1 weakest CC and rotate through remaining weak CCs to test combinations.
        chosen = [weak_ccs[0]]
        for j in range(1, k_pick):
            idx = 1 + ((i + j - 1) % max(1, len(weak_ccs) - 1))
            if idx < len(weak_ccs) and weak_ccs[idx] not in chosen:
                chosen.append(weak_ccs[idx])
        specs.append({
            "seed": base_seed + i,
            "level": push_level,
            "target_ccs": chosen,
        })
    return specs
