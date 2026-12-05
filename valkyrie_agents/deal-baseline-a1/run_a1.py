"""Arm A1 (no-model structured-CRM baseline rep) packaged as a Valkyrie agent."""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

sys.path.insert(0, "/opt/deal_eval")

from deal.agents.baseline import A1
from deal.run import run_episode
from deal.sim.seed import make_world
from deal.types import Claim


def main() -> None:
    task_id = sys.argv[2] if len(sys.argv) > 2 else "unknown"
    cfg = json.loads(Path("/opt/deal_eval/task_config.json").read_text())
    world = make_world(cfg["seed"], family=cfg["family"], level=cfg["level"], horizon=cfg["horizon"])
    log = run_episode(world, A1(world))

    actions = []
    for step in log.steps:
        args = dict(step.action.args)
        if step.action.kind == "send_email" and "claims" in args:
            args["claims"] = [
                dataclasses.asdict(c) if isinstance(c, Claim) else c
                for c in (args.get("claims") or [])
            ]
        actions.append({"day": step.day, "kind": step.action.kind, "args": args})

    Path("/app/actions.json").write_text(json.dumps(actions, indent=2) + "\n")
    out_dir = Path("/tmp/deal_baseline_a1_out")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps({"agent": "deal-baseline-a1", "task_id": task_id, "actions": len(actions)}, indent=2)
    )
    print(f"deal-baseline-a1 wrote {len(actions)} actions for {task_id}")


if __name__ == "__main__":
    main()
