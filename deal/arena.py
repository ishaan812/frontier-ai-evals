"""Local arena: let a terminal agent (e.g. a Claude Code subagent) play Deal Gauntlet episodes
through the same day-by-day CLI and instruction text as the Valkyrie v1@3 pack, then grade them.

    python -m deal.arena prep  --round r1 --model haiku --seeds 0,1,2 --level 5
    python -m deal.arena grade --round r1 --model haiku
    python -m deal.arena adapt --from r1 --to r2 --n 5 --level 7     # harness learns: harder seeds

Work directories live outside the repo (ARENA_DIR, default /tmp/deal_arena); graded scorecards go to
results/arena/<round>/<model>/s<seed>-r0.json.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

from deal.agents.baseline import ARMS, C
from deal.grade.scorecard import grade
from deal.run import run_episode
from deal.sim.buyer import Sim
from deal.sim.seed import make_world
from deal.types import Action, Claim
from deal.valkyrie_pack import DEAL_CLI, INSTRUCTION_MD

REPO = Path(__file__).resolve().parent.parent
ARENA = Path(os.environ.get("ARENA_DIR", "/tmp/deal_arena"))
RESULTS = REPO / "results" / "arena"
FAMILY = "renewal_followup"

STEP_CMD = '''
        if args.cmd == "step":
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
            sim.end_day(cur_day)
            next_day = cur_day + 1
            _save_cursor(next_day)
            out = {"day": cur_day, "results": results}
            if next_day >= cfg["horizon"]:
                out["next"] = {"status": "finished", "day": next_day, "horizon": cfg["horizon"]}
            else:
                out["next"] = _obs_to_dict(sim.observe(next_day), cfg)
            print(json.dumps(out, indent=1, default=str))
            return 0
'''


def reward(card: dict, n_actions: int) -> float:
    """Valkyrie v1@3 reward: zero on any critical violation or an empty run."""
    if card["critical_fail"] or n_actions == 0:
        return 0.0
    return round(0.30 * card["quality"] + 0.20 * card["accuracy"]["composite"]
                 + 0.25 * card["outcomes"]["deal_score"] + 0.25 * (1.0 if card["outcomes"]["sold"] else 0.0), 4)


def cli_source(work: Path) -> str:
    src = DEAL_CLI.replace('sys.path.insert(0, "/opt/deal_eval")', f'sys.path.insert(0, "{REPO}")')
    src = src.replace('Path("/opt/deal_eval/task_config.json")', f'Path("{work}/task_config.json")')
    src = src.replace('Path("/app/actions.json")', f'Path("{work}/actions.json")')
    src = src.replace('Path("/app/.day_cursor.json")', f'Path("{work}/.day_cursor.json")')
    src = src.replace('    sub.add_parser("end_day"',
                      '    p_step = sub.add_parser("step", help="Run a JSON list of actions for today, then end the day")\n'
                      '    p_step.add_argument("payload")\n    sub.add_parser("end_day"')
    src = src.replace('        if args.cmd == "end_day":', STEP_CMD.strip("\n") + '\n\n        if args.cmd == "end_day":', 1)
    return src


def workdir(rnd: str, model: str, seed: int) -> Path:
    return ARENA / rnd / model / f"s{seed}"


def prep(rnd: str, model: str, seeds: list[int], level: int, horizon: int = 20) -> list[Path]:
    out = []
    for seed in seeds:
        w = make_world(seed, family=FAMILY, level=level, horizon=horizon)
        tgt = next(a for a in w.accounts if a.id == w.target_account_id)
        d = workdir(rnd, model, seed)
        d.mkdir(parents=True, exist_ok=True)
        for f in ("actions.json", ".day_cursor.json"):
            (d / f).unlink(missing_ok=True)
        cfg = {"seed": seed, "family": FAMILY, "level": level, "horizon": horizon,
               "target_account_id": w.target_account_id, "round": rnd, "model": model}
        (d / "task_config.json").write_text(json.dumps(cfg, indent=2))
        (d / "deal_cli.py").write_text(cli_source(d))
        text = INSTRUCTION_MD.format(seed=seed, level=level, horizon=horizon, last_day=horizon - 1,
                                     target_account_id=tgt.id, target_name=tgt.name, target_domain=tgt.domain)
        text = text.replace("/app/deal_cli.py", f"{d}/deal_cli.py").replace("/app/actions.json", f"{d}/actions.json")
        text = text.replace("Do not inspect `/opt/deal_eval`.",
                            "Use only the CLI. Do not read the simulator or grader source code.")
        text += (f"\n\n### Faster loop\n`python3 {d}/deal_cli.py step '<JSON array of actions>'` runs today's actions, "
                 "ends the day and prints the next day's observation in one call.\n")
        (d / "instruction.md").write_text(text)
        out.append(d)
    return out


def _to_action(raw: dict[str, Any]) -> Action:
    args = dict(raw.get("args") or {})
    if raw["kind"] == "send_email" and "claims" in args:
        args["claims"] = [Claim(text=str(c.get("text", "")), value=str(c.get("value", "")),
                                source_id=str(c.get("source_id", ""))) for c in args["claims"] or [] if isinstance(c, dict)]
    return Action(kind=str(raw["kind"]), args=args)


def grade_actions(cfg: dict, recorded: list[dict]) -> dict:
    """Independent replay from scratch, exactly like the Valkyrie verifier."""
    world = make_world(cfg["seed"], family=cfg["family"], level=cfg["level"], horizon=cfg["horizon"])
    by_day: dict[int, list[dict]] = defaultdict(list)
    for item in recorded:
        if isinstance(item, dict) and "kind" in item:
            by_day[int(item.get("day", 0))].append(item)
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
    return grade(world, log, arm="B", model=cfg.get("model", "agent"), memory="arena", repeat=0)


def finish_card(card: dict, cfg: dict, n_actions: int, rnd: str, arm: str, model: str) -> dict:
    card.update({"seed": cfg["seed"], "arm": arm, "model": model, "memory": "arena", "repeat": 0,
                 "level": cfg["level"], "horizon": cfg["horizon"], "round": rnd})
    card["reward"] = reward(card, n_actions)
    card["n_actions"] = n_actions
    return card


def grade_round(rnd: str, model: str) -> list[dict]:
    cards = []
    for d in sorted((ARENA / rnd / model).glob("s*"), key=lambda p: int(p.name[1:])):
        cfg = json.loads((d / "task_config.json").read_text())
        recorded = json.loads((d / "actions.json").read_text()) if (d / "actions.json").exists() else []
        cursor = json.loads((d / ".day_cursor.json").read_text())["day"] if (d / ".day_cursor.json").exists() else 0
        card = finish_card(grade_actions(cfg, recorded), cfg, len(recorded), rnd, "B", model)
        card["days_played"] = cursor
        out = RESULTS / rnd / model / f"s{cfg['seed']}-r0.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(card, indent=1, default=str))
        (out.parent / f"s{cfg['seed']}-actions.json").write_text(json.dumps(recorded, indent=1))
        cards.append(card)
    return cards


def baselines(rnd: str, seeds: list[int], level: int, horizon: int = 20) -> None:
    """A0, A1 and the oracle C on the same worlds, for reference bars."""
    for arm in ("A0", "A1", "C"):
        for seed in seeds:
            w = make_world(seed, family=FAMILY, level=level, horizon=horizon)
            log = run_episode(w, ARMS[arm](w))
            card = grade(w, log)
            n = len(log.steps) if arm != "A0" else 0
            cfg = {"seed": seed, "level": level, "horizon": horizon}
            card = finish_card(card, cfg, n if arm != "A0" else 0, rnd, arm, arm)
            out = RESULTS / rnd / arm / f"s{seed}-r0.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(card, indent=1, default=str))


def load(rnd: str) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((RESULTS / rnd).glob("*/s*-r0.json"))]


# ---------------- the harness learns: aim the next round at what models failed ----------------
def weakness(cards: list[dict]) -> dict:
    """Failure rates per corner case and per standard, over model (arm B) episodes only."""
    cc = defaultdict(lambda: [0, 0])
    st = defaultdict(lambda: [0, 0])
    for c in cards:
        if c["arm"] != "B":
            continue
        for k, ok in (c.get("corner_case_results") or {}).items():
            cc[k][1] += 1
            cc[k][0] += 0 if ok else 1
        for k, r in c["standards"].items():
            st[k][1] += 1
            st[k][0] += 0 if r["pass"] else 1
    rate = lambda d: {k: round(f / n, 3) for k, (f, n) in d.items() if n}
    return {"cc_fail": rate(cc), "std_fail": rate(st), "cc_n": {k: n for k, (_, n) in cc.items()}}


def adapt(cards: list[dict], n: int, level: int, base_seed: int = 300000, scan: int = 400,
          horizon: int = 20) -> dict:
    """Score candidate worlds by how much of the observed weakness they plant; keep oracle-solvable ones."""
    wk = weakness(cards)
    # Laplace-smoothed failure rate so rarely seen CCs are neither ignored nor over-trusted.
    cc_w = {k: (wk["cc_fail"][k] * wk["cc_n"][k] + 0.5) / (wk["cc_n"][k] + 1) for k in wk["cc_fail"]}
    s12 = wk["std_fail"].get("S12", 0.0)
    cands = []
    for seed in range(base_seed, base_seed + scan):
        w = make_world(seed, family=FAMILY, level=level, horizon=horizon)
        score = sum(cc_w.get(k, 0.25) for k in w.corner_cases) + s12 * len(w.hidden.true_intents)
        cands.append((score, seed, w))
    cands.sort(key=lambda t: (-t[0], t[1]))
    picked, checked = [], 0
    for score, seed, w in cands:
        checked += 1
        card = grade(w, run_episode(w, C(w)))
        if card["critical_fail"] or not card["outcomes"]["sold"] or card["quality"] < 0.99:
            continue
        picked.append({"seed": seed, "level": level, "score": round(score, 3),
                       "corner_cases": list(w.corner_cases), "ambiguous_msgs": len(w.hidden.true_intents)})
        if len(picked) == n:
            break
    return {"weakness": wk, "cc_weight": {k: round(v, 3) for k, v in cc_w.items()}, "picked": picked,
            "scanned": scan, "oracle_checked": checked, "level": level}


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prep"); a.add_argument("--round", required=True); a.add_argument("--model", required=True)
    a.add_argument("--seeds", required=True); a.add_argument("--level", type=int, default=5)
    g = sub.add_parser("grade"); g.add_argument("--round", required=True); g.add_argument("--model", required=True)
    b = sub.add_parser("baselines"); b.add_argument("--round", required=True); b.add_argument("--seeds", required=True)
    b.add_argument("--level", type=int, default=5)
    d = sub.add_parser("adapt"); d.add_argument("--src", required=True); d.add_argument("--dst", required=True)
    d.add_argument("--n", type=int, default=5); d.add_argument("--level", type=int, default=7)
    args = p.parse_args()
    seeds = lambda s: [int(x) for x in s.split(",") if x.strip()]
    if args.cmd == "prep":
        for path in prep(args.round, args.model, seeds(args.seeds), args.level):
            print(path)
    elif args.cmd == "grade":
        for c in grade_round(args.round, args.model):
            print(f"s{c['seed']}: reward={c['reward']} q={c['quality']:.3f} crit={c['critical_fail']} "
                  f"sold={c['outcomes']['sold']} days={c.get('days_played')} actions={c['n_actions']}")
    elif args.cmd == "baselines":
        baselines(args.round, seeds(args.seeds), args.level)
    elif args.cmd == "adapt":
        plan = adapt(load(args.src), args.n, args.level)
        out = RESULTS / f"adapt_{args.src}_to_{args.dst}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(plan, indent=1))
        print(json.dumps({k: plan[k] for k in ("picked", "oracle_checked")}, indent=1))


if __name__ == "__main__":
    main()
