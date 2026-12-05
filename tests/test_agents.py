"""Youhanna's checks: same actions give the same log; C clears every world;
A1 beats A0 on average; B's parser drops malformed actions."""
import json
from dataclasses import asdict

from deal.agents.tools import Tools
from deal.agents.baseline import ARMS
from deal.agents.llm import B
from deal.run import make_world, Sim, grade, run_episode


def _run(arm, seed, level=5):
    w = make_world(seed, level=level)
    log = run_episode(w, ARMS[arm](w))
    return w, log, grade(w, log)


def test_same_actions_same_log():
    _, a, _ = _run("A1", 3)
    _, b, _ = _run("A1", 3)
    assert json.dumps(asdict(a), default=str) == json.dumps(asdict(b), default=str)


def test_c_clears_every_world():
    """Solvability: C fails no critical standard and sells on every seed.
    Non-critical misses (S04/S12 on cadence-sensitive champions, S05/S07 grader
    scope) are reported, not asserted: see NOTES.md."""
    for seed in range(0, 20):
        w, log, card = _run("C", seed)
        assert not card["critical_fail"], (seed, {k: v for k, v in card["standards"].items() if not v["pass"]})
        assert log.outcomes["sold"], (seed, log.outcomes, {k: v for k, v in card["standards"].items() if not v["pass"]})


def test_a1_beats_a0_on_average():
    a0 = [_run("A0", s)[2]["outcomes"]["deal_score"] for s in range(10)]
    a1 = [_run("A1", s)[2]["outcomes"]["deal_score"] for s in range(10)]
    assert sum(a1) / len(a1) > sum(a0) / len(a0)


def test_llm_parser_drops_malformed_actions():
    w = make_world(0)
    b = B(w, model="x")
    assert b._action({"kind": "send_quote", "args": {"to": ["a@b.c"], "amount": "lots"}}) is None
    assert b._action({"kind": "fly", "args": {}}) is None
    a = b._action({"kind": "send_email", "args": {"to": ["a@b.c"], "body": "hi", "tags": {},
                                                  "claims": [{"text": "t", "value": "v", "source_id": "rec-1"}]}})
    assert a is not None and a.args["claims"][0].source_id == "rec-1"
    assert b._json('```json\n{"actions": []}\n```') == {"actions": []}
    assert b._json("nonsense") is None
