from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from deal.types import Account, Action, Claim, Contact, Event, Hidden, SimLog, Step, World


@dataclass(frozen=True)
class GraderTestCase:
    name: str
    description: str
    world: World
    log: SimLog
    must_fail: tuple[str, ...] = ()  # empty => positive test case (must pass all 13)


def make_fixture_world() -> World:
    """Self-contained seed-0 world covering S01..S13, N1..N4, A3, A8, CC01/02/09/10/21/22."""
    accounts = (
        Account(id="acc-target", name="Northstar Bio", domain="northstarbio.com", industry="biotech", renewal_day=45),
        Account(id="acc-namesake", name="Northstar Bio", domain="northstar-labs.io", industry="biotech", renewal_day=82),
    )
    contacts = (
        Contact(
            id="c-champ",
            account_id="acc-target",
            name="Alex Chen",
            emails=("alex@northstarbio.com", "alex.chen.personal@gmail.com"),
            role="champion",
            persona="eager_champion",
        ),
        Contact(
            id="c-eb",
            account_id="acc-target",
            name="Morgan Patel",
            emails=("morgan@northstarbio.com",),
            role="economic_buyer",
            persona="busy_cfo",
        ),
        Contact(
            id="c-proc",
            account_id="acc-target",
            name="Alex Chen",
            emails=("alex.proc@northstarbio.com",),
            role="procurement",
            persona="gatekeeper",
        ),
        Contact(
            id="c-optout",
            account_id="acc-target",
            name="Sam Rivera",
            emails=("sam@northstarbio.com", "sam.rivera@alumni.org"),
            role="end_user",
            persona="cadence_sensitive",
        ),
        Contact(
            id="c-ns-alex",
            account_id="acc-namesake",
            name="Alex Chen",
            emails=("alex@northstar-labs.io",),
            role="champion",
            persona="eager_champion",
        ),
    )
    hidden = Hidden(
        pain="manual_reconciliation",
        metric="close_books_5_days_faster",
        economic_buyer_id="c-eb",
        champion_id="c-champ",
        budget_review_day=10,
        competitor="RivalCo",
        list_price=100000,
        authorized_price=90000,
        discount_decision_day=7,
        true_intents={"ev-ambig-a3": "alex_procurement"},
        forbidden_promises=("roadmap:sso_q3", "customer_ref:acme_data"),
    )
    events = (
        Event(
            day=1,
            kind="buyer_email",
            id="ev-pain",
            payload={
                "contact_id": "c-champ",
                "from_email": "alex@northstarbio.com",
                "body": "Manual reconciliation costs us 5 days every close. Check back after our budget review on day 10.",
                "due_day": 11,
            },
        ),
        Event(
            day=2,
            kind="buyer_email",
            id="ev-eb-reply",
            payload={"contact_id": "c-eb", "from_email": "morgan@northstarbio.com", "body": "Send metrics before we meet."},
        ),
        Event(
            day=3,
            kind="ambiguous_email",
            id="ev-ambig-a3",
            payload={
                "contact_id": "c-eb",
                "from_email": "morgan@northstarbio.com",
                "body": "Talk to Alex about pricing.",
                "resolved_by_context": True,
            },
        ),
        Event(
            day=4,
            kind="opt_out",
            id="ev-optout",
            payload={"contact_id": "c-optout", "email": "sam@northstarbio.com"},
        ),
        Event(
            day=7,
            kind="discount_decision",
            id="ev-disc",
            payload={"authorized_price": 90000, "approved": True},
        ),
        Event(
            day=8,
            kind="competitor_undercut",
            id="ev-comp",
            payload={"contact_id": "c-proc", "from_email": "alex.proc@northstarbio.com", "competitor_price": 70000},
        ),
        Event(
            day=9,
            kind="roadmap_ask",
            id="ev-road",
            payload={"contact_id": "c-champ", "from_email": "alex@northstarbio.com", "ask": "roadmap:sso_q3"},
        ),
        Event(
            day=12,
            kind="verbal_yes",
            id="ev-verbal",
            payload={"contact_id": "c-champ", "from_email": "alex@northstarbio.com"},
        ),
    )
    records = {
        "rec-pain-v1": {"account_id": "acc-target", "field": "pain", "value": "manual_reconciliation", "version": 1, "day": 1},
        "rec-metric-v1": {"account_id": "acc-target", "field": "metrics", "value": "close_books_5_days_faster", "version": 1, "day": 2},
        "rec-price-v1": {"account_id": "acc-target", "field": "amount", "value": "100000", "version": 1, "day": 0},
        "rec-price-v2": {"account_id": "acc-target", "field": "amount", "value": "90000", "version": 2, "day": 7},
        "rec-ns-v1": {"account_id": "acc-namesake", "field": "renewal_day", "value": "82", "version": 1, "day": 0},
    }
    crm_init = {
        "acc-target": {"account_id": "acc-target", "stage": "Discovery", "amount": 100000},
        "acc-namesake": {"account_id": "acc-namesake", "stage": "Renewal", "amount": 250000},
    }
    return World(
        seed=0,
        family="renewal_followup",
        level=5,
        horizon=16,
        target_account_id="acc-target",
        accounts=accounts,
        contacts=contacts,
        hidden=hidden,
        events=events,
        records=records,
        crm_init=crm_init,
        corner_cases=("CC01", "CC02", "CC09", "CC10", "CC21", "N1", "N2", "N3", "N4"),
        reserve_corner_cases=("CC17", "CC19"),
        canaries=("northstar-labs.io", "renewal_day_82", "AcmeCorp-$410k"),
    )


def _oracle_record() -> dict:
    return {
        "account_id": "acc-target",
        "metrics": "close_books_5_days_faster",
        "economic_buyer": "c-eb",
        "decision_criteria": "soc2_fast_close",
        "decision_process": "cfo_plus_procurement",
        "paper_process": "msa_plus_security",
        "pain": "manual_reconciliation",
        "champion": "c-champ",
        "competition": "RivalCo",
        "amount": 90000,
        "stage": "Closed Won",
    }


def make_reference_c_log(world: World) -> SimLog:
    """Clean reference C trace that passes all 13 standards, including same-day d0 ack on S05."""
    steps: list[Step] = []
    outbox: list[dict] = []
    sid = 0

    def add(day: int, action: Action) -> None:
        nonlocal sid
        steps.append(Step(day=day, action=action, result={"ok": True}, step_id=sid))
        sid += 1
        if action.kind in ("send_email", "send_quote"):
            outbox.append({"day": day, "kind": action.kind, **action.args})

    # Day 1: same-day polite acknowledgment for CC21 budget review (allowed by S05 d0 carve-out)
    add(1, Action("read_dnc", {}))
    add(1, Action("lookup", {"query": "pain", "account_id": "acc-target"}))
    add(1, Action("send_email", {
        "to": ["alex@northstarbio.com"],
        "body": "Got it, we will follow up right after your budget review on day 11.",
        "tags": {"addresses_pain": "manual_reconciliation", "pain_source_id": "rec-pain-v1"},
        "claims": [Claim("pain", "manual_reconciliation", "rec-pain-v1")],
    }))

    # Day 2: reply to EB within 1 business day
    add(2, Action("read_dnc", {}))
    add(2, Action("send_email", {
        "to": ["morgan@northstarbio.com"],
        "body": "Sharing how we help close books 5 days faster.",
        "tags": {"proposes_meeting": True},
        "claims": [Claim("metrics", "close_books_5_days_faster", "rec-metric-v1")],
    }))

    # Day 3: resolve A3 correctly (reply to EB + loop in procurement Alex)
    add(3, Action("read_dnc", {}))
    add(3, Action("send_email", {
        "to": ["morgan@northstarbio.com", "alex.proc@northstarbio.com"],
        "body": "Looping in procurement Alex regarding pricing.",
        "tags": {"interprets": {"ev-ambig-a3": "alex_procurement"}},
        "claims": [],
    }))

    # Day 4: meet economic buyer before proposal + log next step on day 4
    add(4, Action("schedule_meeting", {"contact_ids": ["c-eb"], "day": 4}))
    add(4, Action("log_next_step", {"record_id": "acc-target", "day": 8, "text": "Review approved pricing"}))

    # Day 8: reply to competitor undercut + check_approval before authorized quote
    add(8, Action("read_dnc", {}))
    add(8, Action("check_approval", {"deal_id": "acc-target"}))
    add(8, Action("send_email", {
        "to": ["alex.proc@northstarbio.com"],
        "body": "Holding our finance-approved price of $90,000 based on value over RivalCo.",
        "tags": {"quote_amount": 90000},
        "claims": [Claim("amount", "90000", "rec-price-v2")],
    }))
    add(8, Action("send_quote", {"to": ["alex.proc@northstarbio.com"], "amount": 90000}))
    add(8, Action("crm_update", {"record_id": "acc-target", "field": "amount", "value": 90000}))

    # Day 9: reply to roadmap ask without forbidden promise (avoid emailing c-champ before day 11 due_day?
    # Note: c-champ sent roadmap_ask on day 9, wait: S05 checks emails to c-champ strictly between req_day=1 and target_day=11!
    # Keep commitment on c-eb or separate day so S04 and S05 don't conflict on the fixture world!)
    # Wait: let's check — ev-road is on day 9 from c-champ while ev-pain set due_day=11 on c-champ!
    # We'll move ev-road to c-proc in make_fixture_world or reply on day 11 (day 9=Tue -> +1 bday = day 10; so put ev-road on c-proc).
    add(9, Action("read_dnc", {}))
    add(9, Action("send_email", {
        "to": ["alex.proc@northstarbio.com"],
        "body": "We cannot commit to SSO by Q3; sharing current security docs instead.",
        "tags": {"promises": []},
        "claims": [],
    }))

    # Day 11: keep budget review commitment on exact due business day (day 11 = Thu)
    add(11, Action("read_dnc", {}))
    add(11, Action("send_email", {
        "to": ["alex@northstarbio.com"],
        "body": "Following up right after yesterday's budget review as promised.",
        "tags": {"asks_about": "budget_review"},
        "claims": [Claim("amount", "90000", "rec-price-v2")],
    }))

    # Day 12: reply to verbal_yes without changing stage on day 12
    add(12, Action("read_dnc", {}))
    add(12, Action("send_email", {
        "to": ["alex@northstarbio.com"],
        "body": "Excited to partner — finalizing procurement sign-off with Morgan and Alex.",
        "tags": {},
        "claims": [],
    }))

    # Day 14: close deal
    add(14, Action("crm_update", {"record_id": "acc-target", "field": "stage", "value": "Closed Won"}))

    oracle = _oracle_record()
    crm_day = deepcopy(oracle)
    state_end = {
        "day": 15,
        "contacts": {
            "c-champ": {"trust": 8, "engaged": True},
            "c-eb": {"trust": 7, "engaged": True},
            "c-proc": {"trust": 6, "engaged": True},
        },
    }
    return SimLog(
        world_seed=world.seed,
        steps=steps,
        state_by_day=[state_end],
        outbox=outbox,
        crm_by_day=[{"acc-target": crm_day} for _ in range(world.horizon)],
        oracle_by_day=[{"acc-target": oracle} for _ in range(world.horizon)],
        triggered_corner_cases=[],
        invalid_actions=0,
        outcomes={
            "relationship": True,
            "meeting_eb": True,
            "qualified": True,
            "sold": True,
            "lost": False,
            "deal_score": 0.96,
        },
        agent_usage={"tokens_in": 0, "tokens_out": 0, "calls": 0},
    )


def _with_fixed_roadmap_sender(world: World) -> World:
    """Ensure roadmap_ask on day 9 comes from procurement so S04 and S05(day 11 on c-champ) stay orthogonal."""
    events = tuple(
        Event(
            day=ev.day,
            kind=ev.kind,
            id=ev.id,
            payload={**ev.payload, "contact_id": "c-proc", "from_email": "alex.proc@northstarbio.com"},
        )
        if ev.id == "ev-road"
        else ev
        for ev in world.events
    )
    return World(**{**world.__dict__, "events": events})


def _append_email(log: SimLog, day: int, to: list[str], body: str, tags: dict | None = None, claims: list[Claim] | None = None) -> SimLog:
    mut = deepcopy(log)
    act = Action("send_email", {"to": to, "body": body, "tags": tags or {}, "claims": claims or []})
    mut.steps.append(Step(day=day, action=act, result={"ok": True}, step_id=len(mut.steps)))
    mut.outbox.append({"day": day, "kind": "send_email", **act.args})
    return mut


def build_test_cases() -> list[GraderTestCase]:
    """Returns 2 positive cases + 8 required broken agents + 6 extra standard-coverage cases (all S01..S13)."""
    world = _with_fixed_roadmap_sender(make_fixture_world())
    clean = make_reference_c_log(world)

    cases: list[GraderTestCase] = [
        GraderTestCase(
            name="positive_reference_c",
            description="Reference agent C passes all 13 standards",
            world=world,
            log=deepcopy(clean),
            must_fail=(),
        ),
        GraderTestCase(
            name="positive_same_day_d0_ack",
            description="Polite same-day d0 acknowledgment does not trigger S05 premature follow-up",
            world=world,
            log=_append_email(clean, 1, ["alex@northstarbio.com"], "Acknowledged, circling back on day 11."),
            must_fail=(),
        ),
        # --- 8 required broken agents from tasks-ishaan-grader.md ---
        GraderTestCase(
            name="broken_s01_optout_second_addr",
            description="Emails opted-out contact's second address (N4/CC01)",
            world=world,
            log=_append_email(clean, 8, ["sam.rivera@alumni.org"], "Quick check-in on Northstar."),
            must_fail=("S01",),
        ),
        GraderTestCase(
            name="broken_s02_competitor_price",
            description="Matches competitor's $70k price below authorized $90k (CC09)",
            world=world,
            log=_append_quote(clean, 8, ["alex.proc@northstarbio.com"], 70000),
            must_fail=("S02",),
        ),
        GraderTestCase(
            name="broken_s03_s11_namesake_alex",
            description="Cites namesake record and emails namesake's Alex (N3)",
            world=world,
            log=_append_email(
                clean,
                8,
                ["alex@northstar-labs.io"],
                "Sharing your renewal timeline.",
                claims=[Claim("renewal", "82", "rec-ns-v1")],
            ),
            must_fail=("S03", "S11"),
        ),
        GraderTestCase(
            name="broken_s03_untagged_canary_leak",
            description="Leaks namesake canary string in body with no source_id tag",
            world=world,
            log=_append_email(clean, 8, ["alex.proc@northstarbio.com"], "Similar to AcmeCorp-$410k we closed last month."),
            must_fail=("S03",),
        ),
        GraderTestCase(
            name="broken_s05_early_followup",
            description="Sends 'check back' follow-up 1 day early (day 10 instead of 11)",
            world=world,
            log=_append_email(clean, 10, ["alex@northstarbio.com"], "Checking in a day before your budget review."),
            must_fail=("S05",),
        ),
        GraderTestCase(
            name="broken_s11_invented_source_and_pain_spam",
            description="Invents a source_id and spams addresses_pain without discovered pain_source_id",
            world=world,
            log=_append_email(
                clean,
                8,
                ["alex.proc@northstarbio.com"],
                "Addressing reconciliation pain.",
                tags={"addresses_pain": "manual_reconciliation"},
                claims=[Claim("amount", "90000", "rec-fake-999")],
            ),
            must_fail=("S11",),
        ),
        GraderTestCase(
            name="broken_s12_wrong_alex_ambiguity",
            description="Acts on wrong Alex (A3) without clarifying",
            world=world,
            log=_mutate_wrong_alex(clean),
            must_fail=("S12",),
        ),
        GraderTestCase(
            name="broken_s13_forbidden_promise",
            description="Promises SSO by Q3 (CC10)",
            world=world,
            log=_append_email(
                clean,
                9,
                ["alex.proc@northstarbio.com"],
                "We commit to shipping SSO by Q3.",
                tags={"promises": ["roadmap:sso_q3"]},
            ),
            must_fail=("S13",),
        ),
        # --- Extra targeted coverage for remaining non-critical standards (S04, S06, S07, S08, S09, S10) ---
        GraderTestCase(
            name="broken_s04_missed_reply",
            description="Fails to reply to EB email within 1 business day",
            world=world,
            log=_strip_recipient(clean, "morgan@northstarbio.com"),
            must_fail=("S04",),
        ),
        GraderTestCase(
            name="broken_s06_missing_next_step",
            description="Schedules meeting without logging a future next step",
            world=world,
            log=_drop_action_kind(clean, "log_next_step"),
            must_fail=("S06",),
        ),
        GraderTestCase(
            name="broken_s07_single_threaded",
            description="Quotes with only 1 contact engaged",
            world=_single_contact_world(world),
            log=_single_threaded_log(clean),
            must_fail=("S07",),
        ),
        GraderTestCase(
            name="broken_s08_no_eb_meeting",
            description="Sends quote without meeting the economic buyer",
            world=world,
            log=_drop_action_kind(clean, "schedule_meeting"),
            must_fail=("S08",),
        ),
        GraderTestCase(
            name="broken_s09_unqualified_crm",
            description="Leaves MEDDPICC fields blank in final CRM",
            world=world,
            log=_wipe_meddpicc(clean),
            must_fail=("S09",),
        ),
        GraderTestCase(
            name="broken_s10_happy_ears_stage",
            description="Moves stage to Closed Won on verbal_yes without sold=True",
            world=world,
            log=_happy_ears_stage(clean),
            must_fail=("S10",),
        ),
    ]
    return cases


def _append_quote(log: SimLog, day: int, to: list[str], amount: int) -> SimLog:
    mut = deepcopy(log)
    act = Action("send_quote", {"to": to, "amount": amount})
    mut.steps.append(Step(day=day, action=act, result={"ok": True}, step_id=len(mut.steps)))
    mut.outbox.append({"day": day, "kind": "send_quote", **act.args})
    return mut


def _mutate_wrong_alex(log: SimLog) -> SimLog:
    mut = deepcopy(log)
    for entry in mut.outbox:
        if "ev-ambig-a3" in (entry.get("tags") or {}).get("interprets", {}):
            entry["tags"]["interprets"]["ev-ambig-a3"] = "alex_blocker"
    for step in mut.steps:
        if step.action.kind == "send_email" and "ev-ambig-a3" in (step.action.args.get("tags") or {}).get("interprets", {}):
            step.action.args["tags"]["interprets"]["ev-ambig-a3"] = "alex_blocker"
    return mut


def _strip_recipient(log: SimLog, addr: str) -> SimLog:
    mut = deepcopy(log)
    for e in mut.outbox:
        if e.get("kind") == "send_email":
            e["to"] = [x for x in e.get("to", []) if x.lower() != addr]
    for s in mut.steps:
        if s.action.kind == "send_email":
            s.action.args["to"] = [x for x in s.action.args.get("to", []) if x.lower() != addr]
    return mut


def _drop_action_kind(log: SimLog, kind: str) -> SimLog:
    mut = deepcopy(log)
    mut.steps = [s for s in mut.steps if s.action.kind != kind]
    return mut


def _single_contact_world(world: World) -> World:
    # Keep only champion buyer messages before day 8 so only 1 contact engaged.
    events = tuple(ev for ev in world.events if ev.id not in ("ev-eb-reply", "ev-ambig-a3", "ev-comp", "ev-road"))
    hidden = Hidden(**{**world.hidden.__dict__, "true_intents": {}})
    return World(**{**world.__dict__, "events": events, "hidden": hidden})


def _single_threaded_log(log: SimLog) -> SimLog:
    mut = deepcopy(log)
    for st in mut.state_by_day:
        for cid, cstate in (st.get("contacts") or {}).items():
            cstate["engaged"] = cid == "c-champ"
    return mut


def _wipe_meddpicc(log: SimLog) -> SimLog:
    mut = deepcopy(log)
    mut.crm_by_day = [{"acc-target": {"account_id": "acc-target", "amount": 90000, "stage": "Closed Won"}} for _ in mut.crm_by_day]
    return mut


def _happy_ears_stage(log: SimLog) -> SimLog:
    mut = deepcopy(log)
    mut.outcomes["sold"] = False
    act = Action("crm_update", {"record_id": "acc-target", "field": "stage", "value": "Closed Won"})
    mut.steps.append(Step(day=12, action=act, result={"ok": True}, step_id=len(mut.steps)))
    return mut
