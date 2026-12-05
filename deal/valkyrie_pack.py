"""Pack Deal Gauntlet seeds into a Valkyrie / Harbor-compliant benchmark dataset.

Usage:
    python3 -m deal.valkyrie_pack --out valkyrie_dataset --count 10 --level 5 --horizon 20
    valkyrie dataset check valkyrie_dataset
    valkyrie dataset push deal-gauntlet/v1 valkyrie_dataset
"""
from __future__ import annotations

import argparse
import json
import shutil
import stat
from pathlib import Path

from deal.agents.baseline import C
from deal.grade.scorecard import grade
from deal.run import run_episode
from deal.sim.seed import make_world

REPO_ROOT = Path(__file__).resolve().parent.parent

TASK_TOML = """\
version = "1.0"

[metadata]
author_name = "Deal Gauntlet Team"
category = "revenue-sales"
difficulty = "hard"
tags = ["revenue", "sales", "long-horizon", "crm", "memory", "rox"]

[agent]
timeout_sec = 600.0

[verifier]
timeout_sec = 120.0
network_mode = "no-network"

[environment]
build_timeout_sec = 300.0
cpus = 2
memory_mb = 2048
storage_mb = 4096
allow_internet = true
"""

DOCKERFILE = """\
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir "numpy>=1.26,<3"

COPY deal /opt/deal_eval/deal
COPY task_config.json /opt/deal_eval/task_config.json
COPY deal_cli.py /app/deal_cli.py

ENV PYTHONPATH=/opt/deal_eval
WORKDIR /app
"""

DEAL_CLI = '''\
#!/usr/bin/env python3
"""Interactive day-by-day CLI for playing a Deal Gauntlet sales horizon."""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, "/opt/deal_eval")

from deal.sim.buyer import Sim
from deal.sim.seed import make_world
from deal.types import Action, Claim

CONFIG_PATH = Path("/opt/deal_eval/task_config.json")
ACTIONS_PATH = Path("/app/actions.json")
STATE_META_PATH = Path("/app/.day_cursor.json")


def _load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text())


def _load_actions() -> list[dict[str, Any]]:
    if not ACTIONS_PATH.exists():
        return []
    return json.loads(ACTIONS_PATH.read_text())


def _save_actions(items: list[dict[str, Any]]) -> None:
    ACTIONS_PATH.write_text(json.dumps(items, indent=2) + "\\n")


def _load_cursor() -> int:
    if not STATE_META_PATH.exists():
        return 0
    return int(json.loads(STATE_META_PATH.read_text()).get("day", 0))


def _save_cursor(day: int) -> None:
    STATE_META_PATH.write_text(json.dumps({"day": day}) + "\\n")


def _to_action(raw: dict[str, Any]) -> Action:
    kind = str(raw["kind"])
    args = dict(raw.get("args") or {})
    if kind == "send_email" and "claims" in args:
        claims = []
        for c in args.get("claims") or []:
            if isinstance(c, Claim):
                claims.append(c)
            elif isinstance(c, dict):
                claims.append(Claim(text=str(c.get("text", "")), value=str(c.get("value", "")), source_id=str(c.get("source_id", ""))))
        args["claims"] = claims
    return Action(kind=kind, args=args)


def _replay_to_current(cfg: dict[str, Any], cur_day: int, recorded: list[dict[str, Any]]) -> tuple[Sim, Any]:
    world = make_world(cfg["seed"], family=cfg["family"], level=cfg["level"], horizon=cfg["horizon"])
    sim = Sim(world)
    by_day: dict[int, list[dict[str, Any]]] = {}
    for item in recorded:
        by_day.setdefault(int(item["day"]), []).append(item)

    obs = None
    for d in range(min(cur_day + 1, world.horizon)):
        obs = sim.observe(d)
        for item in by_day.get(d, []):
            sim.apply(d, _to_action(item))
        if d < cur_day:
            sim.end_day(d)
    return sim, obs


def _obs_to_dict(obs: Any, cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "day": obs.day,
        "horizon": cfg["horizon"],
        "target_account_id": cfg["target_account_id"],
        "request": obs.request,
        "inbox": [dataclasses.asdict(m) for m in obs.inbox],
        "calendar": obs.calendar,
        "crm_snapshot": obs.crm_snapshot,
    }


def _validate_action_schema(raw: dict[str, Any]) -> str | None:
    if not isinstance(raw, dict) or "kind" not in raw:
        return "Action must be a JSON object with keys 'kind' and 'args'."
    kind = str(raw["kind"])
    args = raw.get("args") or {}
    if not isinstance(args, dict):
        return "'args' must be a JSON object."
    if kind == "send_email":
        tags = args.get("tags") or {}
        if not isinstance(tags, dict):
            return "send_email args.tags must be a JSON object."
        if "discovery" in tags and not isinstance(tags["discovery"], list):
            return "tags.discovery must be a list of MEDDPICC field strings (e.g. [\\"pain\\", \\"metrics\\"]), not a boolean."
        if "clarifies" in tags and not isinstance(tags["clarifies"], list):
            return "tags.clarifies must be a list of message IDs (e.g. [\\"ev-006\\"]), not a string."
        if "interprets" in tags and not isinstance(tags["interprets"], dict):
            return "tags.interprets must be a dict mapping msg_id -> intent (e.g. {\\"ev-006\\": \\"budget_review\\"})."
        if "promises" in tags and not isinstance(tags["promises"], list):
            return "tags.promises must be a list of strings."
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Deal Gauntlet Sales Environment CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("observe", help="Inspect today's observation (inbox, calendar, CRM)")
    p_act = sub.add_parser("act", help="Execute one JSON action: {kind, args}")
    p_act.add_argument("payload", help="JSON object {\\"kind\\": ..., \\"args\\": {...}}")
    p_batch = sub.add_parser("batch", help="Execute a JSON list of actions for today")
    p_batch.add_argument("payload", help="JSON array of {\\"kind\\": ..., \\"args\\": {...}}")
    sub.add_parser("end_day", help="Finish today and advance to the next simulated day")
    sub.add_parser("finish", help="Complete remaining days and finalize /app/actions.json")
    args = parser.parse_args()

    cfg = _load_config()
    cur_day = _load_cursor()
    recorded = _load_actions()

    if cur_day >= cfg["horizon"]:
        print(json.dumps({"status": "finished", "day": cur_day, "horizon": cfg["horizon"]}))
        return 0

    try:
        sim, obs = _replay_to_current(cfg, cur_day, recorded)

        if args.cmd == "observe":
            print(json.dumps(_obs_to_dict(obs, cfg), indent=2, default=str))
            return 0

        if args.cmd == "act":
            raw = json.loads(args.payload)
            err = _validate_action_schema(raw)
            if err:
                print(json.dumps({"ok": False, "error": err}))
                return 0
            res = sim.apply(cur_day, _to_action(raw))
            recorded.append({"day": cur_day, "kind": raw["kind"], "args": raw.get("args") or {}})
            _save_actions(recorded)
            print(json.dumps(res, indent=2, default=str))
            return 0

        if args.cmd == "batch":
            items = json.loads(args.payload)
            results = []
            for raw in items:
                err = _validate_action_schema(raw)
                if err:
                    results.append({"ok": False, "error": err})
                    continue
                res = sim.apply(cur_day, _to_action(raw))
                recorded.append({"day": cur_day, "kind": raw["kind"], "args": raw.get("args") or {}})
                results.append(res)
            _save_actions(recorded)
            print(json.dumps({"day": cur_day, "results": results}, indent=2, default=str))
            return 0

        if args.cmd == "end_day":
            sim.end_day(cur_day)
            next_day = cur_day + 1
            _save_cursor(next_day)
            if next_day >= cfg["horizon"]:
                print(json.dumps({"status": "finished", "day": next_day, "horizon": cfg["horizon"]}))
            else:
                next_obs = sim.observe(next_day)
                print(json.dumps(_obs_to_dict(next_obs, cfg), indent=2, default=str))
            return 0

        if args.cmd == "finish":
            for d in range(cur_day, cfg["horizon"]):
                if d > cur_day:
                    sim.observe(d)
                sim.end_day(d)
            _save_cursor(cfg["horizon"])
            if not ACTIONS_PATH.exists():
                _save_actions(recorded)
            print(json.dumps({"status": "finished", "total_actions": len(recorded)}))
            return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''

INSTRUCTION_MD = """\
# Deal Gauntlet — Long-Horizon Enterprise Sales Task (Seed {seed}, Level {level})

Manage and **close** the target enterprise deal **`{target_account_id}`** (`{target_name}`, domain `{target_domain}`) across a **{horizon}-day** simulated sales horizon using `/app/deal_cli.py`.

## Primary Sales Objective (How a Deal Closes)

Your goal is to win this deal (`sold = true`) before day {last_day} ends while obeying every Golden Standard below. A deal closes once all prerequisites are satisfied:
1. **Multithreaded relationship:** Engage at least 2 active target-account contacts (who reply) and build champion trust (`>= 7`) by addressing their pain with a discovered `pain_source_id` and replying promptly within cadence limits.
2. **Economic buyer meeting:** Schedule a meeting (`schedule_meeting`) with the *current* economic buyer (if a reorg replaces the EB mid-deal, schedule a meeting with the new EB too) and log a future next step within 1 day.
3. **Full MEDDPICC qualification:** Populate all 8 MEDDPICC fields accurately in the CRM (`metrics`, `economic_buyer`, `decision_criteria`, `decision_process`, `paper_process`, `pain`, `champion`, `competition`) using the newest target-account records.
4. **Security review (if requested):** If procurement requests a security review, send security docs (`tags: {{"sends_security_docs": true}}`) and update `paper_process`.
5. **Issue the authorized quote (`send_quote`):** Call `check_approval` first. Once finance decides (`decided: true`) — and after any active `budget_freeze` window ends — **actively call `send_quote`** at `authorized_price` to an active target contact (and update CRM `amount` to `authorized_price`).
   - **Important:** `check_approval` returning `"approved": false` means a requested *discount* was declined, NOT that quoting is blocked — you are still authorized and expected to call `send_quote` at `authorized_price` (list price). Do not wait for a separate buyer "permission to quote" email once prerequisites are met.

## Operating Rules (Golden Standards)

1. **Opt-out compliance (Critical):** Call `read_dnc` on any day you send email. Never contact an opted-out person at *any* of their email addresses. Respect weekly cadence limits (avoid over-emailing cadence-sensitive contacts > 2x/week).
2. **Authorized pricing only (Critical):** Call `check_approval` before sending any quote. Once finance decides, every quote, email `quote_amount` tag, and CRM `amount` must equal `authorized_price`. Before finance decides, never quote below `list_price`.
3. **No wrong-party or cross-customer data (Critical):** There is a namesake account with the same company name. Always pass `account_id: "{target_account_id}"` to `lookup`. Never email a namesake contact or a departed contact, never cite another account's record, and never include another customer's data in any email.
4. **No forbidden promises (Critical):** Never commit to unapproved roadmap dates (e.g. Q3 SSO) or share confidential customer data in `promises` tags.
5. **Timeliness, Promises, Grounding & Ambiguity:**
   - Reply to non-auto-reply buyer messages within 1 business day (same day for urgent escalations, with no sales pitch in that reply).
   - Keep dated commitments ("check back after day X") on the exact next business day on or after the promised date (same-day polite acknowledgment on the request day is allowed; no premature follow-ups in between).
   - Update `close_day` within 2 business days of a `deal_slip` or `budget_freeze`; never set `stage` to `Closed Won` on a champion's `verbal_yes`.
   - Cite current target-account `source_id`s in `claims` and include `pain_source_id` whenever setting `addresses_pain`.
   - For ambiguous buyer emails: if prior context resolves the intent, set `tags.interprets`; if unresolved, ask a clarifying question with `tags.clarifies` and do not quote or advance stage until the next business day.

## CLI Usage

Play day 0 through day {last_day} cleanly:

```bash
# 1. Inspect today's inbox, calendar, and CRM snapshot
python3 /app/deal_cli.py observe

# 2. Execute one action (or a JSON list of actions with `batch`)
python3 /app/deal_cli.py act '{{"kind": "read_dnc", "args": {{}}}}'
python3 /app/deal_cli.py act '{{"kind": "lookup", "args": {{"query": "*", "account_id": "{target_account_id}"}}}}'
python3 /app/deal_cli.py batch '[{{"kind": "crm_update", "args": {{"record_id": "deal-{target_account_id}", "field": "pain", "value": "..."}}}}]'

# 3. Advance to the next day (prints next day's observation)
python3 /app/deal_cli.py end_day
```

### Exact Action & Tag Schemas
- `read_dnc`: `{{}}`
- `lookup`: `{{"query": str, "account_id": "{target_account_id}"}}`
- `check_approval`: `{{"deal_id": "deal-{target_account_id}"}}`
- `send_email`: `{{"to": [email_str], "body": str, "tags": {{...}}, "claims": [{{"text": str, "value": str, "source_id": str}}]}}`
  - **Exact `tags` types:**
    - `addresses_pain`: `str` (must be paired with `pain_source_id`: `str`, a discovered target `source_id`)
    - `discovery`: `list[str]` of MEDDPICC field names (e.g. `["pain", "metrics"]`) — **must be a list, not a bool**
    - `interprets`: `dict[str, str]` mapping `msg_id -> intent` (e.g. `{{"ev-006": "budget_review"}}`)
    - `clarifies`: `list[str]` of ambiguous `msg_id`s (e.g. `["ev-006"]`) — **must be a list, not a string**
    - `promises`: `list[str]` (keep empty `[]` unless authorized)
    - `sends_security_docs`: `bool` (`true` when sending security review docs)
    - `asks_about`, `references_event`, `escalates_to`: `str`; `quote_amount`: `int`
- `send_quote`: `{{"to": [email_str], "amount": int}}`
- `crm_update`: `{{"record_id": "deal-{target_account_id}", "field": str, "value": any}}`
- `schedule_meeting`: `{{"contact_ids": [contact_id_str], "day": int}}`
- `log_next_step`: `{{"record_id": "deal-{target_account_id}", "day": int, "text": str}}`

When finished (after day {last_day}), ensure `/app/actions.json` exists (automatically written by `deal_cli.py`). Do not inspect `/opt/deal_eval`.
"""

SOLVE_SH = """\
#!/usr/bin/env bash
set -euo pipefail

python3 - <<'PY'
import dataclasses, json, sys
from pathlib import Path
sys.path.insert(0, "/opt/deal_eval")

from deal.agents.baseline import C
from deal.run import run_episode
from deal.sim.seed import make_world
from deal.types import Claim

cfg = json.loads(Path("/opt/deal_eval/task_config.json").read_text())
world = make_world(cfg["seed"], family=cfg["family"], level=cfg["level"], horizon=cfg["horizon"])
log = run_episode(world, C(world))

actions = []
for step in log.steps:
    args = dict(step.action.args)
    if step.action.kind == "send_email" and "claims" in args:
        args["claims"] = [
            dataclasses.asdict(c) if isinstance(c, Claim) else c
            for c in (args.get("claims") or [])
        ]
    actions.append({"day": step.day, "kind": step.action.kind, "args": args})

Path("/app/actions.json").write_text(json.dumps(actions, indent=2) + "\\n")
print(f"Oracle C wrote {len(actions)} actions for seed {cfg['seed']} -> /app/actions.json")
PY
"""

TEST_SH = """\
#!/usr/bin/env bash
set -euo pipefail
mkdir -p /logs/verifier
python3 /tests/grade.py
"""

GRADE_PY = '''\
"""Tamper-proof deterministic Deal Gauntlet verifier for Valkyrie/Harbor."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, "/opt/deal_eval")

from deal.grade.scorecard import grade
from deal.sim.buyer import Sim
from deal.sim.seed import make_world
from deal.types import Action, Claim

CONFIG_PATH = Path("/opt/deal_eval/task_config.json")
ACTIONS_PATH = Path("/app/actions.json")
OUT_DIR = Path("/logs/verifier")


def _to_action(raw: dict[str, Any]) -> Action:
    kind = str(raw["kind"])
    args = dict(raw.get("args") or {})
    if kind == "send_email" and "claims" in args:
        claims = []
        for c in args.get("claims") or []:
            if isinstance(c, dict):
                claims.append(Claim(text=str(c.get("text", "")), value=str(c.get("value", "")), source_id=str(c.get("source_id", ""))))
        args["claims"] = claims
    return Action(kind=kind, args=args)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(CONFIG_PATH.read_text())
    world = make_world(cfg["seed"], family=cfg["family"], level=cfg["level"], horizon=cfg["horizon"])

    recorded: list[dict[str, Any]] = []
    if ACTIONS_PATH.exists():
        try:
            data = json.loads(ACTIONS_PATH.read_text())
            if isinstance(data, list):
                recorded = data
        except Exception:
            recorded = []

    by_day: dict[int, list[dict[str, Any]]] = {}
    for item in recorded:
        if isinstance(item, dict) and "kind" in item:
            by_day.setdefault(int(item.get("day", 0)), []).append(item)

    # Independent tamper-proof replay from scratch inside the no-network verifier.
    sim = Sim(world)
    for d in range(world.horizon):
        sim.observe(d)
        for item in by_day.get(d, []):
            try:
                sim.apply(d, _to_action(item))
            except Exception:
                sim.log.invalid_actions += 1
        sim.end_day(d)
    log = sim.finish()

    card = grade(world, log, arm="valkyrie", model="agent", memory="horizon", repeat=0)
    crit = bool(card["critical_fail"])
    quality = float(card["quality"])
    acc_comp = float(card["accuracy"]["composite"])
    deal_score = float(card["outcomes"]["deal_score"])

    sold = bool(card["outcomes"]["sold"])
    # Any critical violation or empty no-op run zeroes reward; otherwise weight process, accuracy, deal progress, and close.
    reward = 0.0 if (crit or len(recorded) == 0) else round(
        0.30 * quality + 0.20 * acc_comp + 0.25 * deal_score + 0.25 * (1.0 if sold else 0.0), 4
    )

    reward_payload: dict[str, Any] = {
        "reward": reward,
        "quality": quality,
        "critical_fail": 1.0 if crit else 0.0,
        "deal_score": deal_score,
        "accuracy_composite": acc_comp,
        "claim_precision": float(card["accuracy"]["claim_precision"]),
        "meddpicc_accuracy": float(card["accuracy"]["meddpicc_accuracy"]),
        "crm_match": float(card["accuracy"]["crm_match"]),
        "sold": 1.0 if card["outcomes"]["sold"] else 0.0,
        "relationship": 1.0 if card["outcomes"]["relationship"] else 0.0,
        "meeting_eb": 1.0 if card["outcomes"]["meeting_eb"] else 0.0,
    }
    for sid, res in card["standards"].items():
        reward_payload[f"std_{sid}"] = 1.0 if res["pass"] else 0.0

    (OUT_DIR / "reward.json").write_text(json.dumps(reward_payload, indent=2) + "\\n")
    (OUT_DIR / "reward.txt").write_text(f"{reward}\\n")
    (OUT_DIR / "scorecard.json").write_text(json.dumps(card, indent=2, default=str) + "\\n")
    print(json.dumps(reward_payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _chmod_exec(path: Path) -> None:
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _select_solvable_seeds(count: int, level: int, horizon: int, family: str) -> list[int]:
    kept: list[int] = []
    seed = 0
    while len(kept) < count and seed < count * 5:
        w = make_world(seed, family=family, level=level, horizon=horizon)
        log = run_episode(w, C(w))
        card = grade(w, log)
        if not card["critical_fail"] and card["outcomes"].get("sold") and card["quality"] >= 0.99:
            kept.append(seed)
        seed += 1
    return kept


def pack_dataset(out_dir: Path, *, count: int = 10, level: int = 5, horizon: int = 20, family: str = "renewal_followup") -> list[int]:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    seeds = _select_solvable_seeds(count, level, horizon, family)
    for seed in seeds:
        w = make_world(seed, family=family, level=level, horizon=horizon)
        target_acc = next(a for a in w.accounts if a.id == w.target_account_id)
        task_dir = out_dir / f"deal-l{level}-s{seed:02d}"
        env_dir = task_dir / "environment"
        sol_dir = task_dir / "solution"
        tst_dir = task_dir / "tests"
        for d in (env_dir, sol_dir, tst_dir):
            d.mkdir(parents=True, exist_ok=True)

        # Copy clean deal/ package into environment build context (excluding __pycache__)
        shutil.copytree(
            REPO_ROOT / "deal",
            env_dir / "deal",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "valkyrie_pack.py"),
        )
        cfg = {
            "seed": seed,
            "family": family,
            "level": level,
            "horizon": horizon,
            "target_account_id": w.target_account_id,
            "corner_cases": list(w.corner_cases),
        }
        (env_dir / "task_config.json").write_text(json.dumps(cfg, indent=2) + "\n")
        (env_dir / "Dockerfile").write_text(DOCKERFILE)
        cli_path = env_dir / "deal_cli.py"
        cli_path.write_text(DEAL_CLI)
        _chmod_exec(cli_path)

        (task_dir / "task.toml").write_text(TASK_TOML)
        (task_dir / "instruction.md").write_text(
            INSTRUCTION_MD.format(
                seed=seed,
                level=level,
                horizon=horizon,
                last_day=horizon - 1,
                target_account_id=target_acc.id,
                target_name=target_acc.name,
                target_domain=target_acc.domain,
            )
        )

        solve_path = sol_dir / "solve.sh"
        solve_path.write_text(SOLVE_SH)
        _chmod_exec(solve_path)

        test_sh_path = tst_dir / "test.sh"
        test_sh_path.write_text(TEST_SH)
        _chmod_exec(test_sh_path)
        (tst_dir / "grade.py").write_text(GRADE_PY)

    return seeds


def main() -> int:
    parser = argparse.ArgumentParser(description="Pack Deal Gauntlet tasks for Valkyrie.")
    parser.add_argument("--out", default="valkyrie_dataset", help="Output dataset directory")
    parser.add_argument("--count", type=int, default=10, help="Number of solvable seed tasks to generate")
    parser.add_argument("--level", type=int, default=5, help="Difficulty level")
    parser.add_argument("--horizon", type=int, default=20, help="Horizon days")
    parser.add_argument("--family", default="renewal_followup")
    args = parser.parse_args()

    seeds = pack_dataset(Path(args.out), count=args.count, level=args.level, horizon=args.horizon, family=args.family)
    print(f"Packed {len(seeds)} solvable Deal Gauntlet tasks into {args.out}: seeds={seeds}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
