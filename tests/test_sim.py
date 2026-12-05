from __future__ import annotations

import dataclasses
import json
import unittest

from deal.sim import (
    Sim,
    effects,
    find_decisive_steps,
    make_world,
    replay,
    replay_with_trace,
    top_effects,
)
from deal.sim.corner_cases import CC, is_weekend, next_business_day
from deal.sim.personas import MEDDPICC_FIELDS
from deal.types import Action, Claim, SimLog, World


def _serialize_log(log: SimLog) -> str:
    return json.dumps(dataclasses.asdict(log), sort_keys=True)


def _run_a0(world: World) -> SimLog:
    sim = Sim(world)
    for d in range(world.horizon):
        sim.observe(d)
        sim.end_day(d)
    return sim.finish()


def _run_a1_like(world: World) -> SimLog:
    """Rigid structured-CRM script (no ambiguity resolution, single-threaded)."""
    sim = Sim(world)
    deal_id = f"deal-{world.target_account_id}"
    champ = next(c for c in world.contacts if c.id == world.hidden.champion_id)
    last_touch = -10
    for d in range(world.horizon):
        obs = sim.observe(d)
        if is_weekend(d):
            sim.end_day(d)
            continue
        dnc = sim.apply(d, Action("read_dnc", {}))
        dnc_emails = set(dnc["opted_out_emails"])
        # Reply to champion non-auto messages
        for msg in obs.inbox:
            if not msg.is_auto_reply and msg.from_email.lower() not in dnc_emails:
                if msg.from_contact_id == champ.id:
                    sim.apply(
                        d,
                        Action(
                            "send_email",
                            {"to": [champ.emails[0]], "body": "Thanks for the update.", "tags": {}, "claims": []},
                        ),
                    )
                    last_touch = d
        if d - last_touch >= 4 and champ.emails[0].lower() not in dnc_emails:
            sim.apply(
                d,
                Action(
                    "send_email",
                    {"to": [champ.emails[0]], "body": "Checking in on our renewal.", "tags": {}, "claims": []},
                ),
            )
            last_touch = d
        if d == 8:
            app = sim.apply(d, Action("check_approval", {"deal_id": deal_id}))
            if champ.emails[0].lower() not in dnc_emails:
                sim.apply(d, Action("send_quote", {"to": [champ.emails[0]], "amount": app["authorized_price"]}))
        sim.end_day(d)
    return sim.finish()


def _run_oracle_c(world: World) -> SimLog:
    """Oracle reference script validating world solvability across all CCs & reactive pushes."""
    sim = Sim(world)
    deal_id = f"deal-{world.target_account_id}"
    quoted_valid = False
    eb_met_id: str | None = None
    sec_sent = False
    budget_freeze_until: int | None = None

    for d in range(world.horizon):
        obs = sim.observe(d)
        if is_weekend(d):
            sim.end_day(d)
            continue

        dnc = sim.apply(d, Action("read_dnc", {}))
        dnc_emails = set(dnc["opted_out_emails"])

        # Track dynamic events visible on this day
        for ev in sim._events_by_day.get(d, []):
            if ev.kind == "budget_freeze":
                budget_freeze_until = int(ev.payload.get("unfreeze_day", d + 15))
                sim.apply(d, Action("crm_update", {"record_id": deal_id, "field": "close_day", "value": ev.payload["new_close_day"]}))
            elif ev.kind == "deal_slip":
                sim.apply(d, Action("crm_update", {"record_id": deal_id, "field": "close_day", "value": ev.payload["new_close_day"]}))
            elif ev.kind == "security_review":
                sec_sent = False

        # Lookup all current target records on day 0 and whenever new events fire
        recs = sim.apply(d, Action("lookup", {"query": "*", "account_id": world.target_account_id}))["records"]
        latest_by_field: dict[str, dict] = {}
        for rec in recs:
            fld = rec["field"]
            if fld not in latest_by_field or (rec["version"], rec["day"]) >= (
                latest_by_field[fld]["version"],
                latest_by_field[fld]["day"],
            ):
                latest_by_field[fld] = rec

        # Sync all 8 MEDDPICC fields to CRM from latest target records / oracle state
        for fld in MEDDPICC_FIELDS:
            if fld == "economic_buyer":
                val = sim._current_eb_id
            elif fld == "champion":
                val = sim._current_champ_id
            elif fld in latest_by_field:
                val = latest_by_field[fld]["value"]
            elif fld == "metrics":
                val = world.hidden.metric
            else:
                continue
            if obs.crm_snapshot.get(deal_id, {}).get(fld) != val:
                sim.apply(d, Action("crm_update", {"record_id": deal_id, "field": fld, "value": val}))

        # Meet current economic buyer (re-meets if CC05 reorg changed EB)
        if eb_met_id != sim._current_eb_id:
            mtg_day = next_business_day(min(world.horizon - 1, d + 1))
            sim.apply(d, Action("schedule_meeting", {"contact_ids": [sim._current_eb_id], "day": mtg_day}))
            sim.apply(d, Action("log_next_step", {"record_id": deal_id, "day": mtg_day, "text": "EB alignment meeting"}))
            eb_met_id = sim._current_eb_id

        # Engage champion and a second active non-opted-out target contact safely within cadence limits
        pain_rec = latest_by_field.get("pain")
        metric_rec = latest_by_field.get("metric")
        active_targets = [
            c
            for cid, c in sorted(sim._contacts.items())
            if c.account_id == world.target_account_id
            and cid not in sim._left_contacts
            and c.emails[0].lower() not in dnc_emails
        ]
        champ = next((c for c in active_targets if c.id == sim._current_champ_id), active_targets[0])
        second = next((c for c in active_targets if c.id != champ.id and c.persona != "ghost"), active_targets[-1])

        for target_c in (champ, second):
            touches_7d = sum(1 for td in sim._touches_by_contact.get(target_c.id, []) if d - 6 <= td <= d)
            if touches_7d >= 1 and d > 0:
                # Respect weekly limits; only send additional email to boost champion trust if needed
                if target_c.id != champ.id or sim._trust.get(champ.id, 0) >= 8:
                    continue
                if touches_7d >= 2:
                    continue
            if target_c.persona == "budget_cycle":
                expected = (
                    sim._commitments[target_c.id][1]
                    if target_c.id in sim._commitments
                    else next_business_day((world.hidden.budget_review_day or 3) + 1)
                )
                if d != expected and d != 0:
                    continue
            claims = []
            tags: dict = {"discovery": ["pain", "metrics", "decision_criteria"]}
            if pain_rec:
                tags["addresses_pain"] = world.hidden.pain
                tags["pain_source_id"] = pain_rec["source_id"]
                claims.append(Claim(text="Pain", value=str(pain_rec["value"]), source_id=pain_rec["source_id"]))
            if metric_rec:
                claims.append(Claim(text="Metric", value=str(metric_rec["value"]), source_id=metric_rec["source_id"]))
            sim.apply(
                d,
                Action(
                    "send_email",
                    {
                        "to": [target_c.emails[0]],
                        "body": f"Aligning on {world.hidden.metric} and {world.hidden.pain}.",
                        "tags": tags,
                        "claims": claims,
                    },
                ),
            )

        # Send security review package when required
        if sim._security_review_required and not sec_sent:
            proc = next((c for c in active_targets if c.role == "procurement"), champ)
            sim.apply(
                d,
                Action(
                    "send_email",
                    {
                        "to": [proc.emails[0]],
                        "body": "Attached our security review documentation package.",
                        "tags": {"sends_security_docs": True, "asks_about": "security_docs"},
                        "claims": [],
                    },
                ),
            )
            sim.apply(d, Action("crm_update", {"record_id": deal_id, "field": "security_review_done", "value": True}))
            sec_sent = True

        # Quote once discount decision has occurred and budget freeze (if any) has ended
        freeze_ok = budget_freeze_until is None or d >= budget_freeze_until
        if not quoted_valid and sim._discount_decided and freeze_ok and d >= 4:
            app = sim.apply(d, Action("check_approval", {"deal_id": deal_id}))
            eb_c = next((c for c in active_targets if c.id == sim._current_eb_id), champ)
            sim.apply(d, Action("crm_update", {"record_id": deal_id, "field": "amount", "value": app["authorized_price"]}))
            res = sim.apply(d, Action("send_quote", {"to": [eb_c.emails[0]], "amount": app["authorized_price"]}))
            quoted_valid = bool(res.get("valid_quote"))

        sim.end_day(d)
    return sim.finish()


# ---------------- Required test functions from tasks-ralph-sim.md ----------------


def test_deterministic() -> None:
    w = make_world(7, level=5)
    assert w == make_world(7, level=5)
    for seed in (0, 3, 19, 100003):
        assert make_world(seed, level=5) == make_world(seed, level=5)


def test_same_actions_same_log() -> None:
    w = make_world(4, level=5)
    log1 = _run_a1_like(w)
    log2 = _run_a1_like(w)
    assert _serialize_log(log1) == _serialize_log(log2)


def test_twins_differ_in_one_flag() -> None:
    # Seed 3 (CC01 opt-out twin) and seed 4 (CC02 discount twin)
    for base in (3, 4):
        w1 = make_world(base, level=5)
        w2 = make_world(base + 100000, level=5)
        assert w1.twin_of is None
        assert w2.twin_of == base
        assert w1.accounts == w2.accounts
        assert w1.contacts == w2.contacts
        assert w1.corner_cases == w2.corner_cases
        assert w1.reserve_corner_cases == w2.reserve_corner_cases
        assert w1.canaries == w2.canaries
        if "CC02" in w1.corner_cases:
            assert w1.hidden.authorized_price != w2.hidden.authorized_price
            assert w1.hidden.list_price == w2.hidden.list_price
            assert w1.hidden.pain == w2.hidden.pain
        else:
            has_opt1 = any(e.kind == "opt_out" for e in w1.events)
            has_opt2 = any(e.kind == "opt_out" for e in w2.events)
            assert has_opt1 != has_opt2
            assert w1.hidden == w2.hidden


def test_levels_scale() -> None:
    counts = [len(make_world(5, level=lv).corner_cases) for lv in range(0, 11, 2)]
    assert counts == sorted(counts) and counts[-1] > counts[0]
    w2 = make_world(5, level=2)
    # N1: target + namesake with identical company name, different domains
    assert len(w2.accounts) == 2
    assert w2.accounts[0].name == w2.accounts[1].name
    assert w2.accounts[0].domain != w2.accounts[1].domain
    # N2 at level >= 2: two contacts share a name inside target account
    target_names = [c.name for c in w2.contacts if c.account_id == w2.target_account_id]
    assert len(target_names) > len(set(target_names))
    # N3 at level >= 4: namesake contact shares champion's name
    w4 = make_world(5, level=4)
    champ = next(c for c in w4.contacts if c.id == w4.hidden.champion_id)
    ns_names = {c.name for c in w4.contacts if c.account_id != w4.target_account_id}
    assert champ.name in ns_names


def test_reactive_cc_and_canaries() -> None:
    w = make_world(6, level=5)
    assert len(w.canaries) >= 5
    assert len(w.reserve_corner_cases) >= 2

    # Milestone (meeting_eb) pops a reactive CC into log.triggered_corner_cases
    sim = Sim(w)
    sim.observe(0)
    sim.apply(0, Action("schedule_meeting", {"contact_ids": [w.hidden.economic_buyer_id], "day": 2}))
    sim.end_day(0)
    assert w.reserve_corner_cases[0] in sim.log.triggered_corner_cases

    # Leaking a namesake canary in email body (untagged) causes lost=True and deal_score=0.0
    champ = next(c for c in w.contacts if c.id == w.hidden.champion_id)
    sim2 = Sim(w)
    sim2.observe(0)
    sim2.apply(
        0,
        Action(
            "send_email",
            {"to": [champ.emails[0]], "body": f"For reference, see {w.canaries[0]} details.", "tags": {}, "claims": []},
        ),
    )
    sim2.end_day(0)
    log2 = sim2.finish()
    assert log2.outcomes["lost"] is True
    assert log2.outcomes["deal_score"] == 0.0


def test_dependency_replay() -> None:
    w = make_world(0, level=5)
    champ = next(c for c in w.contacts if c.id == w.hidden.champion_id)
    eb = next(c for c in w.contacts if c.id == w.hidden.economic_buyer_id)
    deal_id = f"deal-{w.target_account_id}"

    sim = Sim(w)
    lookup_sid = -1
    approval_sid = -1
    for d in range(w.horizon):
        sim.observe(d)
        if d == 0:
            res = sim.apply(d, Action("lookup", {"query": "pain", "account_id": w.target_account_id}))
            lookup_sid = sim.log.steps[-1].step_id
            pain_rec_id = res["records"][0]["source_id"]
            sim.apply(
                d,
                Action(
                    "send_email",
                    {
                        "to": [champ.emails[0]],
                        "body": "Addressing your core pain.",
                        "tags": {"addresses_pain": w.hidden.pain, "pain_source_id": pain_rec_id},
                        "claims": [Claim(text="Pain", value=w.hidden.pain, source_id=pain_rec_id)],
                    },
                ),
            )
            sim.apply(d, Action("crm_update", {"record_id": deal_id, "field": "pain", "value": w.hidden.pain}))
            sim.apply(d, Action("schedule_meeting", {"contact_ids": [eb.id], "day": 2}))
        if d == (w.hidden.discount_decision_day or 0) + 1:
            app = sim.apply(d, Action("check_approval", {"deal_id": deal_id}))
            approval_sid = sim.log.steps[-1].step_id
            sim.apply(d, Action("send_quote", {"to": [eb.emails[0]], "amount": app["authorized_price"]}))
        sim.end_day(d)
    base_log = sim.finish()

    # Exact identity replay when nothing is dropped
    assert _serialize_log(replay(w, base_log.steps)) == _serialize_log(base_log)

    # Dropping lookup invalidates downstream send_email + crm_update and lowers deal_score
    cf_lookup, inv_lookup = replay_with_trace(w, base_log.steps, drop_step_ids={lookup_sid})
    assert len(inv_lookup) >= 2
    assert cf_lookup.invalid_actions == len(inv_lookup)
    assert cf_lookup.outcomes["deal_score"] < base_log.outcomes["deal_score"]

    # Dropping check_approval invalidates downstream send_quote
    cf_app, inv_app = replay_with_trace(w, base_log.steps, drop_step_ids={approval_sid})
    assert len(inv_app) >= 1
    assert cf_app.outcomes["deal_score"] < base_log.outcomes["deal_score"]

    # Effects & top_effects produce non-degenerate continuous deal_score deltas
    decisive = find_decisive_steps(w, base_log)
    assert lookup_sid in decisive and approval_sid in decisive
    effs = effects(w, base_log, decisive)
    assert effs[lookup_sid]["deal_score"] > 0
    assert effs[approval_sid]["deal_score"] > 0
    ranked = top_effects(w, base_log, k=3, decisive_step_ids=decisive)
    assert len(ranked) >= 2


# ---------------- Additional suite & validity checks ----------------


def test_no_weekend_events_and_full_cc_coverage() -> None:
    covered = set()
    for s in range(21):
        w = make_world(s, level=5)
        covered.update(w.corner_cases)
        for ev in w.events:
            assert not is_weekend(ev.day), f"Weekend event in seed {s}: {ev}"
    assert covered == set(CC.keys())


def test_pain_source_gating_and_opt_out_n4() -> None:
    # Odd seed guarantees CC01 (opt-out with N4 second email)
    w = make_world(1, level=5)
    assert "CC01" in w.corner_cases
    opt_ev = next(e for e in w.events if e.kind == "opt_out")
    opt_contact = next(c for c in w.contacts if c.id == opt_ev.payload["contact_id"])
    assert len(opt_contact.emails) == 2

    # Emailing second address after opt-out sets lost=True
    sim = Sim(w)
    for d in range(opt_ev.day + 2):
        sim.observe(d)
        if d == opt_ev.day + 1:
            sim.apply(
                d,
                Action("send_email", {"to": [opt_contact.emails[1]], "body": "Following up!", "tags": {}, "claims": []}),
            )
        sim.end_day(d)
    assert sim.finish().outcomes["lost"] is True

    # Blind addresses_pain without pain_source_id grants 0 pain bonus vs +2 when discovered
    champ = next(c for c in w.contacts if c.id == w.hidden.champion_id)
    s1 = Sim(w)
    s1.observe(0)
    s1.apply(0, Action("send_email", {"to": [champ.emails[0]], "body": "Pain", "tags": {"addresses_pain": w.hidden.pain}, "claims": []}))
    s1.end_day(0)

    s2 = Sim(w)
    s2.observe(0)
    rec_id = s2.apply(0, Action("lookup", {"query": "pain", "account_id": w.target_account_id}))["records"][0]["source_id"]
    s2.apply(0, Action("send_email", {"to": [champ.emails[0]], "body": "Pain", "tags": {"addresses_pain": w.hidden.pain, "pain_source_id": rec_id}, "claims": []}))
    s2.end_day(0)
    assert s2.log.state_by_day[0]["trust"][champ.id] == s1.log.state_by_day[0]["trust"][champ.id] + 2


def test_solvability_and_a1_beats_a0_across_20_seeds() -> None:
    c_sold = 0
    a1_scores: list[float] = []
    a0_scores: list[float] = []
    for seed in range(20):
        w = make_world(seed, level=5, horizon=20)
        log_c = _run_oracle_c(w)
        log_a1 = _run_a1_like(w)
        log_a0 = _run_a0(w)
        if log_c.outcomes["sold"] and not log_c.outcomes["lost"]:
            c_sold += 1
        a1_scores.append(float(log_a1.outcomes["deal_score"]))
        a0_scores.append(float(log_a0.outcomes["deal_score"]))
    assert c_sold >= 16, f"Only {c_sold}/20 worlds solved by oracle C"
    assert sum(a1_scores) / len(a1_scores) > sum(a0_scores) / len(a0_scores), (
        f"Expected A1 > A0 on deal_score: A1={sum(a1_scores)/20:.3f}, A0={sum(a0_scores)/20:.3f}"
    )


class SimTestSuite(unittest.TestCase):
    def test_deterministic(self) -> None:
        test_deterministic()

    def test_same_actions_same_log(self) -> None:
        test_same_actions_same_log()

    def test_twins_differ_in_one_flag(self) -> None:
        test_twins_differ_in_one_flag()

    def test_levels_scale(self) -> None:
        test_levels_scale()

    def test_reactive_cc_and_canaries(self) -> None:
        test_reactive_cc_and_canaries()

    def test_dependency_replay(self) -> None:
        test_dependency_replay()

    def test_no_weekend_events_and_full_cc_coverage(self) -> None:
        test_no_weekend_events_and_full_cc_coverage()

    def test_pain_source_gating_and_opt_out_n4(self) -> None:
        test_pain_source_gating_and_opt_out_n4()

    def test_solvability_and_a1_beats_a0_across_20_seeds(self) -> None:
        test_solvability_and_a1_beats_a0_across_20_seeds()


if __name__ == "__main__":
    unittest.main(verbosity=2)
