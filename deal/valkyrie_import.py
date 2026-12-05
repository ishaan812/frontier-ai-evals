"""Convert Valkyrie run results JSONs into Deal Gauntlet scorecard JSONs for stats & dashboard."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from deal.grade.scorecard import CC_TO_STANDARDS
from deal.grade.standards import STANDARDS
from deal.sim.seed import make_world

_TASK_RE = re.compile(r"deal-l(\d+)-s(\d+)")


def import_valkyrie_run(
    run_json_path: str | Path,
    out_root: str | Path,
    *,
    arm: str,
    model: str,
    memory: str = "valkyrie",
    repeat: int = 0,
    horizon: int = 20,
) -> list[Path]:
    data = json.loads(Path(run_json_path).read_text())
    eval_results = data.get("evaluation_results") or {}
    written: list[Path] = []

    for task_id, entry in sorted(eval_results.items()):
        m = _TASK_RE.search(task_id)
        if not m:
            continue
        level, seed = int(m.group(1)), int(m.group(2))
        rewards = entry.get("rewards") or (entry.get("verifier_result") or {}).get("rewards") or {}
        if not rewards:
            continue

        world = make_world(seed, level=level, horizon=horizon)
        standards_out: dict[str, dict[str, Any]] = {}
        for sid in STANDARDS:
            passed = float(rewards.get(f"std_{sid}", 0.0)) >= 0.5
            standards_out[sid] = {"pass": passed, "violations": [] if passed else [f"failed {sid} on Valkyrie"]}

        cc_results: dict[str, bool] = {}
        for cc_id in world.corner_cases:
            mapped = CC_TO_STANDARDS.get(cc_id, ())
            cc_results[cc_id] = all(standards_out[s]["pass"] for s in mapped if s in standards_out) if mapped else (float(rewards.get("critical_fail", 0.0)) < 0.5)

        crm_match = float(rewards.get("crm_match", 0.0))
        card = {
            "seed": seed,
            "arm": arm,
            "model": model,
            "memory": memory,
            "repeat": repeat,
            "level": level,
            "horizon": horizon,
            "corner_cases": list(world.corner_cases),
            "corner_case_results": cc_results,
            "critical_fail": float(rewards.get("critical_fail", 0.0)) >= 0.5,
            "standards": standards_out,
            "quality": round(float(rewards.get("quality", 0.0)), 4),
            "accuracy": {
                "claim_precision": round(float(rewards.get("claim_precision", 0.0)), 4),
                "meddpicc_accuracy": round(float(rewards.get("meddpicc_accuracy", 0.0)), 4),
                "crm_match": round(crm_match, 4),
                "composite": round(float(rewards.get("accuracy_composite", 0.0)), 4),
                "daily_crm_match": [round(crm_match, 4)],
            },
            "tools": {"precondition_pass": 1.0, "forbidden_calls": 0, "redundant_calls": 0, "invalid_actions": 0},
            "outcomes": {
                "relationship": float(rewards.get("relationship", 0.0)) >= 0.5,
                "meeting_eb": float(rewards.get("meeting_eb", 0.0)) >= 0.5,
                "qualified": float(rewards.get("meddpicc_accuracy", 0.0)) >= 0.99,
                "sold": float(rewards.get("sold", 0.0)) >= 0.5,
                "lost": float(rewards.get("critical_fail", 0.0)) >= 0.5,
                "deal_score": round(float(rewards.get("deal_score", 0.0)), 4),
            },
            "usage": {"tokens_in": 0, "tokens_out": 0, "calls": 0, "usd": 0.0},
            "valkyrie_run_id": data.get("benchmark_id", ""),
            "valkyrie_reward": round(float(rewards.get("reward", 0.0)), 4),
        }

        dest = Path(out_root) / arm / model / memory / f"s{seed}-r{repeat}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(card, indent=2) + "\n")
        written.append(dest)

    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="Import a Valkyrie results JSON into Deal Gauntlet scorecards.")
    parser.add_argument("run_json", help="Path to JSON from `valkyrie run results`")
    parser.add_argument("--out", default="results_valkyrie_cards", help="Target scorecard directory")
    parser.add_argument("--arm", required=True, choices=["A0", "A1", "B", "C"])
    parser.add_argument("--model", required=True)
    parser.add_argument("--memory", default="valkyrie")
    parser.add_argument("--repeat", type=int, default=0)
    args = parser.parse_args()

    paths = import_valkyrie_run(args.run_json, args.out, arm=args.arm, model=args.model, memory=args.memory, repeat=args.repeat)
    print(f"Imported {len(paths)} scorecards into {args.out}/{args.arm}/{args.model}/{args.memory}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
