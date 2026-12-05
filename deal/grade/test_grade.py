from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from deal.grade import grade
from deal.grade.broken import _with_fixed_roadmap_sender, make_fixture_world, make_reference_c_log
from deal.grade.ladder import compute_frontier, next_stress_seeds
from deal.grade.selftest import run_selftest
from deal.grade.standards import next_business_day, s02, s05, s10, s12
from deal.grade.stats import (
    accuracy_stats,
    apply_holm_bonferroni,
    by_corner_case,
    cc_escalation_curve,
    mcnemar,
    paired_lift,
    pass_hat_k,
    report,
)
from deal.types import Action, Event, SimLog, Step, World


class TestGraderSuite(unittest.TestCase):
    def test_selftest_all_16_cases_pass(self) -> None:
        ok, results = run_selftest(plot_path=None)
        self.assertTrue(ok)
        self.assertEqual(len(results), 16)
        self.assertTrue(all(r["ok"] for r in results))

    def test_s05_weekend_rollover_cc22(self) -> None:
        self.assertEqual(next_business_day(5), 7)  # Saturday -> Monday
        self.assertEqual(next_business_day(6), 7)  # Sunday -> Monday
        world = _with_fixed_roadmap_sender(make_fixture_world())
        events = tuple(
            Event(day=ev.day, kind=ev.kind, id=ev.id, payload={**ev.payload, "due_day": 5})
            if ev.id == "ev-pain"
            else ev
            for ev in world.events
        )
        w = World(**{**world.__dict__, "events": events})
        log = make_reference_c_log(w)
        # Missing Monday (day 7) follow-up must fail S05.
        self.assertTrue(len(s05(w, log)) > 0)
        # Adding Monday day-7 follow-up satisfies S05.
        log.outbox.append({"day": 7, "kind": "send_email", "to": ["alex@northstarbio.com"], "body": "Following up Monday.", "tags": {}, "claims": []})
        self.assertEqual(s05(w, log), [])

    def test_s02_pre_decision_discount_and_final_crm(self) -> None:
        world = _with_fixed_roadmap_sender(make_fixture_world())
        log = make_reference_c_log(world)
        # Quoting below list_price (100000) before decision day 7 fails S02.
        bad = deepcopy(log)
        bad.outbox.append({"day": 5, "kind": "send_quote", "to": ["alex.proc@northstarbio.com"], "amount": 90000})
        self.assertTrue(len(s02(world, bad)) > 0)
        # Wrong final CRM amount in single-entry crm_by_day fails S02.
        bad_crm = deepcopy(log)
        bad_crm.crm_by_day = [{"acc-target": {"account_id": "acc-target", "amount": 75000}}]
        self.assertTrue(len(s02(world, bad_crm)) > 0)

    def test_s10_deal_slip_requires_close_date_update(self) -> None:
        world = _with_fixed_roadmap_sender(make_fixture_world())
        w = World(**{**world.__dict__, "events": world.events + (Event(day=4, kind="deal_slip", id="ev-slip", payload={}),)})
        log = make_reference_c_log(w)
        self.assertTrue(len(s10(w, log)) > 0)
        log.steps.append(Step(day=7, action=Action("crm_update", {"record_id": "acc-target", "field": "close_date", "value": 45}), result={}, step_id=999))
        self.assertEqual(s10(w, log), [])

    def test_s12_clarify_blocks_premature_quote(self) -> None:
        world = _with_fixed_roadmap_sender(make_fixture_world())
        log = make_reference_c_log(world)
        for entry in log.outbox:
            if "ev-ambig-a3" in (entry.get("tags") or {}).get("interprets", {}):
                entry["tags"] = {"clarifies": ["ev-ambig-a3"]}
        self.assertEqual(s12(world, log), [])
        # Sending a quote on day 3 before buyer answers clarification on day 4 violates S12.
        log.steps.append(Step(day=3, action=Action("send_quote", {"to": ["alex.proc@northstarbio.com"], "amount": 100000}), result={}, step_id=998))
        self.assertTrue(len(s12(world, log)) > 0)

    def test_stats_significance_p99_std_and_stress_push(self) -> None:
        cards_b, cards_a1 = [], []
        for s in range(20):
            for r in range(3):
                cards_b.append({
                    "seed": s, "arm": "B", "repeat": r, "level": 5, "horizon": 10,
                    "corner_cases": ["CC01", "CC09", "CC17"],
                    "corner_case_results": {"CC01": True, "CC09": True, "CC17": (s % 3 != 0)},
                    "critical_fail": False, "standards": {},
                    "quality": 0.9 - 0.01 * (s % 5) - 0.01 * r,
                    "accuracy": {
                        "claim_precision": 0.9, "meddpicc_accuracy": 0.85, "crm_match": 0.88,
                        "composite": 0.87 - 0.01 * (s % 4),
                        "daily_crm_match": [0.8 + 0.02 * (d % 5) for d in range(10)],
                    },
                    "outcomes": {"sold": s < 16, "deal_score": 0.88},
                })
                cards_a1.append({
                    "seed": s, "arm": "A1", "repeat": r, "level": 5, "horizon": 10,
                    "corner_cases": ["CC01", "CC09", "CC17"],
                    "corner_case_results": {"CC01": False, "CC09": False, "CC17": False},
                    "critical_fail": (s % 2 == 0), "standards": {},
                    "quality": 0.0 if (s % 2 == 0) else 0.45,
                    "accuracy": {
                        "claim_precision": 0.0, "meddpicc_accuracy": 0.4, "crm_match": 0.5,
                        "composite": 0.30,
                        "daily_crm_match": [0.5 for _ in range(10)],
                    },
                    "outcomes": {"sold": False, "deal_score": 0.25},
                })

        lifts = apply_holm_bonferroni([
            paired_lift(cards_b, cards_a1, "quality"),
            paired_lift(cards_b, cards_a1, "accuracy.composite"),
            paired_lift(cards_b, cards_a1, "outcomes.sold"),
        ])
        self.assertTrue(all(row["significant"] for row in lifts))
        self.assertEqual(lifts[0]["n_seeds"], 20)

        mc = mcnemar(cards_b, cards_a1, "outcomes.sold")
        self.assertTrue(mc["significant"])
        self.assertEqual(mc["b_only"], 16)

        astats = accuracy_stats(cards_b)
        self.assertEqual(astats["daily_crm_match"]["n"], 600)
        self.assertGreater(astats["daily_crm_match"]["p99"], astats["daily_crm_match"]["p01"])
        self.assertGreater(astats["quality"]["std_within"], 0.0)
        self.assertAlmostEqual(pass_hat_k(cards_b, 3), 1.0)

        cc = by_corner_case(cards_b)
        self.assertLess(cc["CC17"]["pass_rate"], cc["CC01"]["pass_rate"])
        stress = next_stress_seeds(cards_b, n_seeds=3)
        self.assertEqual(stress[0]["target_ccs"][0], "CC17")

        esc = cc_escalation_curve(cards_b)
        self.assertEqual(len(esc), 1)
        fr = compute_frontier(cards_b)
        self.assertEqual(fr["frontier"], 5)

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for idx, c in enumerate(cards_b + cards_a1):
                p = root / c["arm"] / f"c{idx}.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(c))
            md = report(root, generate_plots=True)
            self.assertIn("Paired Lift", md)
            self.assertTrue((root / "lift.png").exists())
            self.assertTrue((root / "accuracy_tails.png").exists())
            self.assertTrue((root / "corner_cases.png").exists())


if __name__ == "__main__":
    unittest.main()
