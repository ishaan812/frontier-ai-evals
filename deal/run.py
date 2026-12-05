"""Runner.

  python -m deal.run --arm {A0,A1,B,C} --seeds 0-19 --repeats 3 --level 5 --horizon 20 \\
      --model NAME --memory {hybrid,hot,cold} --concurrency 10 [--stress-push]
  python -m deal.run report

Writes results/{arm}/{model}/{memory}/s{seed}-r{rep}.json: the scorecard from
``grade()`` plus SimLog usage. Episodes run concurrently with per-episode JSON
checkpoints, so a crashed run resumes by skipping finished files.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

from deal.types import SimLog, World
from deal.agents.tools import Tools
from deal.agents.baseline import ARMS
from deal.agents.llm import B

# ---- real modules first, fallbacks second ------------------------------------
try:
    from deal.sim.seed import make_world            # Ralph
    from deal.sim.buyer import Sim                   # Ralph
    SIM_SOURCE = "deal.sim"
except ImportError:
    from deal.agents._fallback import make_world, Sim
    SIM_SOURCE = "deal.agents._fallback"
try:
    from deal.grade.scorecard import grade          # Ishaan
    GRADE_SOURCE = "deal.grade"
except ImportError:
    from deal.agents._fallback import grade
    GRADE_SOURCE = "deal.agents._fallback"

RESULTS = Path(os.environ.get("DEAL_RESULTS") or Path(__file__).resolve().parent.parent / "results").resolve()


def run_episode(world: World, agent) -> SimLog:
    sim = Sim(world)
    for d in range(world.horizon):
        obs = sim.observe(d)
        tools = Tools(sim, d)
        try:
            returned = agent.act(obs, tools) or []
        except Exception:
            returned = []
            print(f"[seed {world.seed} day {d}] agent crashed:\n{traceback.format_exc()}", file=sys.stderr)
        applied = {id(a) for a in tools.applied}
        for a in returned:                       # actions the agent built but did not route through tools
            if id(a) not in applied:
                tools.apply(a)
        sim.end_day(d)
    log = sim.finish()
    usage = getattr(agent, "usage", None)
    if usage:
        log.agent_usage.update({k: v for k, v in usage.items() if isinstance(v, (int, float))})
    log.invalid_actions += getattr(agent, "invalid", 0)
    return log


def make_agent(arm: str, world: World, args) -> object:
    if arm == "B":
        return B(world, model=args.model, memory=args.memory, effort=args.effort, max_tokens=args.max_tokens)
    return ARMS[arm](world)


def parse_seeds(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out


def out_path(arm: str, model: str, memory: str, seed: int, rep: int) -> Path:
    # OpenRouter slugs contain "/" ("qwen/qwen3-235b-a22b"); keep one folder per model.
    return RESULTS / arm / model.replace("/", "__") / memory / f"s{seed}-r{rep}.json"


def run_one(arm: str, seed: int, rep: int, args) -> dict:
    model = args.model if arm == "B" else "none"
    memory = args.memory if arm == "B" else "none"
    path = out_path(arm, model, memory, seed, rep)
    if path.exists() and not args.force:
        return json.loads(path.read_text())
    t0 = time.time()
    world = make_world(seed, family=args.family, level=args.level, horizon=args.horizon)
    agent = make_agent(arm, world, args)
    log = run_episode(world, agent)
    card = grade(world, log)
    card.update({"seed": seed, "arm": arm, "model": model, "memory": memory, "repeat": rep,
                 "level": args.level, "horizon": args.horizon})
    card.setdefault("usage", {}).update({k: v for k, v in log.agent_usage.items()})
    card["usage"]["usd"] = round(card["usage"].get("usd") or est_usd(model, card["usage"]), 4)
    card["meta"] = {"sim": SIM_SOURCE, "grader": GRADE_SOURCE, "seconds": round(time.time() - t0, 2),
                    "steps": len(log.steps), "invalid_actions": log.invalid_actions,
                    "triggered_corner_cases": list(log.triggered_corner_cases),
                    "agent_errors": getattr(agent, "errors", [])[:20]}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(card, indent=1, default=str))
    os.replace(tmp, path)
    if arm == "C" and (card.get("critical_fail") or not card.get("outcomes", {}).get("sold")):
        with open(RESULTS / "dropped.txt", "a") as f:
            f.write(f"seed {seed} level {args.level}: C critical_fail={card.get('critical_fail')} "
                    f"sold={card.get('outcomes', {}).get('sold')}\n")
    return card


PRICES = {"claude-opus-5-5": (4, 20), "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (0.10, 0.50),
          "claude-fable-5-2": (8, 40)}


def est_usd(model: str, usage: dict) -> float:
    pin, pout = PRICES.get(model, (0, 0))
    return round(usage.get("tokens_in", 0) / 1e6 * pin + usage.get("tokens_out", 0) / 1e6 * pout, 4)


def cmd_run(args) -> None:
    seeds = parse_seeds(args.seeds)
    jobs = [(args.arm, s, r) for s in seeds for r in range(args.repeats)]
    if args.stress_push:
        try:
            from deal.grade.ladder import next_stress_seeds
            from deal.agents.summary import load_cards
            extra = next_stress_seeds(load_cards(RESULTS))
            jobs += [(args.arm, s, r) for s in extra for r in range(args.repeats)]
            print(f"stress push: {len(extra)} extra seeds")
        except ImportError:
            print("stress push skipped: deal.grade.ladder not available", file=sys.stderr)
    print(f"{len(jobs)} episodes, arm {args.arm}, sim={SIM_SOURCE}, grader={GRADE_SOURCE}")
    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
        futs = {pool.submit(run_one, arm, s, r, args): (s, r) for arm, s, r in jobs}
        for fut in as_completed(futs):
            s, r = futs[fut]
            try:
                card = fut.result()
                done += 1
                o = card.get("outcomes", {})
                print(f"  s{s}-r{r}: quality={card.get('quality')} crit={card.get('critical_fail')} "
                      f"deal_score={o.get('deal_score')} sold={o.get('sold')} "
                      f"acc={card.get('accuracy', {}).get('composite')}")
            except Exception:
                print(f"  s{s}-r{r}: FAILED\n{traceback.format_exc()}", file=sys.stderr)
    print(f"{done}/{len(jobs)} done in {time.time() - t0:.1f}s -> {RESULTS}")


def cmd_report(args) -> None:
    from deal.agents.summary import build_summary
    from deal.agents.chart import draw_lift
    summary = build_summary(RESULTS)
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=1))
    print(f"wrote {RESULTS / 'summary.json'}")
    try:
        from deal.grade.stats import report          # Ishaan
        report(str(RESULTS))
        print(f"wrote {RESULTS / 'report.md'} (deal.grade.stats.report)")
    except ImportError:
        from deal.agents.summary import write_report_md
        write_report_md(summary, RESULTS / "report.md")
        print(f"wrote {RESULTS / 'report.md'} (fallback)")
    draw_lift(summary, RESULTS / "lift.png")
    print(f"wrote {RESULTS / 'lift.png'}")
    from deal.agents.ui import write_ui
    write_ui(summary, RESULTS / "runner.html")
    print(f"wrote {RESULTS / 'runner.html'}  (results/index.html is built by python -m deal.site)")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="python -m deal.run")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("report", help="summarise results/, draw results/lift.png, write results/runner.html")
    p.add_argument("--arm", choices=["A0", "A1", "B", "C"])
    p.add_argument("--seeds", default="0-19")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--level", type=int, default=5)
    p.add_argument("--horizon", type=int, default=20)
    p.add_argument("--family", default="renewal_followup")
    p.add_argument("--model", default="claude-opus-5-5")
    p.add_argument("--memory", choices=["hybrid", "hot", "cold"], default="hybrid")
    p.add_argument("--effort", default="medium")
    p.add_argument("--max-tokens", type=int, default=4000)
    p.add_argument("--concurrency", type=int, default=10)
    p.add_argument("--stress-push", action="store_true")
    p.add_argument("--force", action="store_true", help="re-run episodes that already have a checkpoint")
    args = p.parse_args(argv)
    if args.cmd == "report":
        cmd_report(args)
    elif args.arm:
        cmd_run(args)
    else:
        p.print_help()


if __name__ == "__main__":
    main()
