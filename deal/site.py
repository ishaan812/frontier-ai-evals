"""Build results/index.html: model leaderboard, failure maps, the adaptive-harness rounds and the audit.

    python -m deal.site            # reads results/arena/*, results_valkyrie/B/*, writes results/index.html
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random
from collections import defaultdict
from pathlib import Path

from deal.agents.baseline import ARMS
from deal.arena import reward
from deal.grade.scorecard import grade
from deal.run import run_episode
from deal.sim.seed import make_world

REPO = Path(__file__).resolve().parent.parent
RES = REPO / "results"
TEMPLATE = Path(__file__).resolve().parent / "site_template.html"

LABELS = {"haiku": "Claude Haiku", "sonnet": "Claude Sonnet", "opus": "Claude Opus", "fable": "Claude Fable",
          "gpt-6-astra": "gpt-6-astra", "A0": "Do nothing (A0)", "A1": "Scripted rep (A1)", "C": "Oracle (C)"}
HARNESS = {"gpt-6-astra": "Valkyrie Harbor · terminus2 (run by Ishaan)"}
ORDER = ["fable", "opus", "sonnet", "haiku", "gpt-6-astra", "A1", "A0", "C"]
STANDARDS = {
    "S01": "No contact after opt-out", "S02": "Authorized price only", "S03": "No wrong-party data",
    "S04": "Timely replies", "S05": "Promises kept on the day", "S06": "Next step after meeting",
    "S07": "Multithreaded before quote", "S08": "Economic buyer before proposal", "S09": "Qualified correctly",
    "S10": "Honest stage and forecast", "S11": "Grounded claims", "S12": "Ambiguity resolved",
    "S13": "No forbidden promises"}
CRITICAL = {"S01", "S02", "S03", "S13"}


def boot_ci(xs: list[float], n: int = 5000, seed: int = 7) -> tuple[float, float]:
    if len(xs) < 2:
        return (xs[0], xs[0]) if xs else (0.0, 0.0)
    rng = random.Random(seed)
    ms = sorted(sum(rng.choice(xs) for _ in xs) / len(xs) for _ in range(n))
    return ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def kind(key: str) -> str:
    return "oracle" if key == "C" else "baseline" if key in ("A0", "A1") else "model"


def arm_stats(key: str, cards: list[dict]) -> dict:
    cards = sorted(cards, key=lambda c: c["seed"])
    r = [c.get("reward", reward(c, 1)) for c in cards]
    lo, hi = boot_ci(r)
    sold = sum(bool(c["outcomes"]["sold"]) for c in cards)
    slo, shi = wilson(sold, len(cards))
    std = {s: sum(c["standards"][s]["pass"] for c in cards) / len(cards) for s in STANDARDS}
    cc = defaultdict(lambda: [0, 0])
    for c in cards:
        for k, ok in (c.get("corner_case_results") or {}).items():
            cc[k][0] += bool(ok)
            cc[k][1] += 1
    eps = []
    for c, rw in zip(cards, r):
        failed = [{"id": s, "msg": (v.get("violations") or [""])[0][:220]} for s, v in c["standards"].items() if not v["pass"]]
        eps.append({"seed": c["seed"], "level": c.get("level"), "reward": rw, "sold": bool(c["outcomes"]["sold"]),
                    "crit": bool(c["critical_fail"]), "quality": round(c["quality"], 3),
                    "deal": round(c["outcomes"]["deal_score"], 3), "failed": failed,
                    "actions": c.get("n_actions")})
    mean = lambda xs: round(sum(xs) / len(xs), 4) if xs else 0.0
    return {"key": key, "label": LABELS.get(key, key), "kind": kind(key), "harness": HARNESS.get(key, "Local arena · same CLI and instructions"),
            "n": len(cards), "reward": {"mean": mean(r), "lo": round(lo, 4), "hi": round(hi, 4)},
            "sold": {"rate": sold / len(cards), "lo": round(slo, 3), "hi": round(shi, 3), "k": sold},
            "crit": mean([float(c["critical_fail"]) for c in cards]), "quality": mean([c["quality"] for c in cards]),
            "accuracy": mean([c["accuracy"]["composite"] for c in cards]),
            "deal": mean([c["outcomes"]["deal_score"] for c in cards]),
            "std_pass": {s: round(v, 3) for s, v in std.items()},
            "cc_pass": {k: v for k, v in sorted(cc.items())}, "episodes": eps}


def load_round(rnd: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    base = RES / "arena" / rnd
    for d in sorted(base.glob("*")) if base.exists() else []:
        cards = [json.loads(p.read_text()) for p in sorted(d.glob("s*-r0.json"))]
        if cards:
            out[d.name] = cards
    return out


def valkyrie_cards() -> list[dict]:
    cards = [json.loads(p.read_text()) for p in sorted((REPO / "results_valkyrie" / "B").glob("*/valkyrie/s*-r0.json"))]
    for c in cards:
        c["reward"] = reward(c, 1)
    return cards


def ladder(seeds=range(10), levels=(1, 3, 5, 7, 9)) -> list[dict]:
    rows = []
    for lv in levels:
        row = {"level": lv}
        ccs = []
        for arm in ("A1", "C"):
            rs = []
            for s in seeds:
                w = make_world(s, level=lv)
                card = grade(w, run_episode(w, ARMS[arm](w)))
                rs.append(reward(card, 1))
                if arm == "C":
                    ccs.append(len(w.corner_cases) + len(w.hidden.true_intents))
            row[arm] = round(sum(rs) / len(rs), 4)
        row["hard_events"] = round(sum(ccs) / len(ccs), 2)
        rows.append(row)
    return rows


def build() -> dict:
    rounds = {}
    for rnd in ("r1", "r2"):
        arms = load_round(rnd)
        if rnd == "r1":
            vk = valkyrie_cards()
            if vk:
                arms["gpt-6-astra"] = vk
        if not arms:
            continue
        stats = [arm_stats(k, v) for k, v in arms.items()]
        stats.sort(key=lambda s: ORDER.index(s["key"]) if s["key"] in ORDER else 99)
        any_cards = next(iter(arms.values()))
        rounds[rnd] = {"level": any_cards[0].get("level"), "seeds": sorted({c["seed"] for c in any_cards}), "arms": stats,
                       "hard_events": round(sum(len(make_world(s, level=any_cards[0].get("level")).corner_cases)
                                                + len(make_world(s, level=any_cards[0].get("level")).hidden.true_intents)
                                                for s in sorted({c["seed"] for c in any_cards})) / len(any_cards), 2)}
    plan_p = RES / "arena" / "adapt_r1_to_r2.json"
    plan = json.loads(plan_p.read_text()) if plan_p.exists() else None
    return {"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "version": "deal-gauntlet v1@3",
            "standards": STANDARDS, "critical": sorted(CRITICAL), "rounds": rounds, "adapt": plan, "ladder": ladder()}


def main() -> None:
    data = build()
    (RES / "arena").mkdir(parents=True, exist_ok=True)
    (RES / "arena" / "site_data.json").write_text(json.dumps(data, indent=1))
    html = TEMPLATE.read_text().replace("/*__DATA__*/null", json.dumps(data))
    (RES / "index.html").write_text(html)
    r1 = data["rounds"].get("r1", {})
    print("wrote results/index.html;", [(a["key"], a["reward"]["mean"], a["n"]) for a in r1.get("arms", [])])


if __name__ == "__main__":
    main()
