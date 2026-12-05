from __future__ import annotations

import random
from typing import Any

from deal.sim.corner_cases import (
    AMBIGUOUS,
    CC,
    NAMESAKES,
    REACTIVE_CC_POOL,
    _ambig_window,
    is_weekend,
    next_business_day,
)
from deal.sim.personas import MEDDPICC_FIELDS, PERSONA_BY_ROLE
from deal.types import Account, Contact, Event, Hidden, Persona, Role, World

TWIN_OFFSET = 100000

FIRST_NAMES: tuple[str, ...] = (
    "Alex", "Maya", "David", "Hannah", "Liam",
    "Priya", "Marcus", "Elena", "Noah", "Sofia",
    "Owen", "Chloe", "Ethan", "Nadia", "Lucas",
    "Rachel", "Caleb", "Tessa", "Victor", "Grace",
)

LAST_NAMES: tuple[str, ...] = (
    "Patel", "Brooks", "Kim", "Chen", "Rivera",
    "Bennett", "Singh", "Morales", "Foster", "Alvarez",
    "Cooper", "Wright", "Hughes", "Price", "Sanders",
    "Ross", "Powell", "Long", "Perry", "Jenkins",
)

ACCOUNTS_POOL: tuple[tuple[str, str, str, str, str], ...] = (
    # (company_name, target_domain, namesake_domain, primary_industry, alt_industry)
    ("Northstar Logistics", "northstarlogistics.io", "northstar-freight.com", "logistics", "retail"),
    ("Meridian Health", "meridianhealth.io", "meridian-clinic.org", "healthcare", "manufacturing"),
    ("Summit FinTech", "summitfintech.com", "summit-capital.co", "fintech", "media"),
    ("Redwood Cloud", "redwoodcloud.io", "redwood-hosting.net", "saas", "energy"),
    ("Harbor Robotics", "harborrobotics.com", "harbor-marine.org", "robotics", "shipping"),
    ("Crestline Foods", "crestlinefoods.com", "crestline-grocers.co", "cpg", "hospitality"),
    ("Kestrel Bio", "kestrelbio.io", "kestrel-labs.net", "biotech", "agriculture"),
    ("Bridgewater Energy", "bridgewaterenergy.io", "bridgewater-grid.com", "energy", "telecom"),
)

PAINS: tuple[str, ...] = (
    "manual_reconciliation",
    "slow_month_end_close",
    "fragmented_audit_trail",
    "missed_sla_alerts",
    "duplicate_data_entry",
)

METRICS: tuple[str, ...] = (
    "close_books_5_days_faster",
    "cut_ops_hours_40_pct",
    "reduce_audit_prep_60_pct",
    "save_180k_annually",
    "cut_incident_triage_50_pct",
)

COMPETITORS: tuple[str, ...] = (
    "RivalSoft",
    "ApexLedger",
    "ClearSync",
    "StrataOps",
    "VeridianCloud",
)

DECISION_CRITERIA_POOL: tuple[str, ...] = (
    "soc2_and_realtime_sync",
    "api_latency_under_200ms",
    "zero_downtime_migration",
    "role_based_audit_logs",
)

LIST_PRICES: tuple[int, ...] = (60000, 80000, 100000, 120000, 150000, 180000)

EXTRA_ROLES: tuple[Role, ...] = ("tech_evaluator", "procurement", "blocker", "end_user")


def _weighted_sample_without_replacement(
    rng: random.Random,
    items: list[tuple[str, float]],
    k: int,
) -> list[str]:
    pool = list(items)
    chosen: list[str] = []
    for _ in range(min(k, len(pool))):
        total = sum(w for _, w in pool)
        if total <= 0:
            idx = rng.randrange(len(pool))
        else:
            r = rng.random() * total
            acc = 0.0
            idx = len(pool) - 1
            for i, (_, w) in enumerate(pool):
                acc += w
                if r <= acc:
                    idx = i
                    break
        chosen.append(pool.pop(idx)[0])
    return chosen


def _dedupe_preserve_order(items: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def make_world(
    seed: int,
    family: str = "renewal_followup",
    level: int = 3,
    horizon: int = 20,
) -> World:
    level = max(0, min(10, int(level)))
    horizon = max(5, int(horizon))

    is_twin = seed >= TWIN_OFFSET
    base_seed = seed - TWIN_OFFSET if is_twin else seed
    twin_of = base_seed if is_twin else None
    rng = random.Random(base_seed)

    # 1. Accounts: target + namesake (N1). Same name always; same industry if level >= 5.
    comp_name, target_domain, ns_domain, primary_ind, alt_ind = rng.choice(ACCOUNTS_POOL)
    target_renewal = next_business_day(max(horizon - 2, 10))
    ns_renewal = target_renewal + rng.randint(6, 14)
    ns_industry = primary_ind if level >= 5 else alt_ind

    target = Account(
        id="acct-target",
        name=comp_name,
        domain=target_domain,
        industry=primary_ind,
        renewal_day=target_renewal,
    )
    namesake = Account(
        id="acct-namesake",
        name=comp_name,
        domain=ns_domain,
        industry=ns_industry,
        renewal_day=ns_renewal,
    )

    # Counters & collision-free name allocator
    ev_counter = [0]
    rec_counter = [0]
    contact_counter = [0]
    used_names: set[str] = set()

    def next_event_id() -> str:
        ev_counter[0] += 1
        return f"ev-{ev_counter[0]:03d}"

    def next_record_id() -> str:
        rec_counter[0] += 1
        return f"rec-{rec_counter[0]:03d}"

    def next_contact_id() -> str:
        contact_counter[0] += 1
        return f"c-{contact_counter[0]:03d}"

    def alloc_name() -> tuple[str, str]:
        for _ in range(100):
            first = rng.choice(FIRST_NAMES)
            last = rng.choice(LAST_NAMES)
            full = f"{first} {last}"
            if full not in used_names:
                used_names.add(full)
                return (first, last)
        for first in FIRST_NAMES:
            for last in LAST_NAMES:
                full = f"{first} {last}"
                if full not in used_names:
                    used_names.add(full)
                    return (first, last)
        raise RuntimeError("Exhausted name pool")

    # 2. Contacts: 3 + level // 3 target contacts (max 6) + namesake contact(s).
    n_target = min(6, 3 + level // 3)
    target_roles: list[Role] = ["champion", "economic_buyer"]
    extra_pool = list(EXTRA_ROLES)
    rng.shuffle(extra_pool)
    for idx in range(n_target - 2):
        target_roles.append(extra_pool[idx % len(extra_pool)])

    contacts: list[Contact] = []
    champion_id = ""
    eb_id = ""
    for role in target_roles:
        first, last = alloc_name()
        cid = next_contact_id()
        persona: Persona = rng.choice(PERSONA_BY_ROLE[role])
        if role == "champion":
            champion_id = cid
        elif role == "economic_buyer":
            eb_id = cid
        contacts.append(
            Contact(
                id=cid,
                account_id=target.id,
                name=f"{first} {last}",
                emails=(f"{first.lower()}.{last.lower()}@{target.domain}",),
                role=role,
                persona=persona,
            )
        )

    # Baseline namesake contact (with exclusive name & email added to canaries)
    ns_first, ns_last = alloc_name()
    ns_full = f"{ns_first} {ns_last}"
    ns_email = f"{ns_first.lower()}.{ns_last.lower()}@{namesake.domain}"
    contacts.append(
        Contact(
            id=next_contact_id(),
            account_id=namesake.id,
            name=ns_full,
            emails=(ns_email,),
            role="economic_buyer",
            persona="busy_cfo",
        )
    )

    # 3. Hidden facts
    pain = rng.choice(PAINS)
    metric = rng.choice(METRICS)
    competitor = rng.choice(COMPETITORS)
    alt_competitors = [c for c in COMPETITORS if c != competitor]
    ns_competitor = f"{rng.choice(alt_competitors)}-{rng.randint(10, 99)}"
    list_price = rng.choice(LIST_PRICES)
    # Distinct namesake amount ending in 400 so it never collides with target prices
    ns_amount = rng.choice([47400, 63400, 87400, 113400, 142400])
    budget_review_day = next_business_day(rng.randint(3, max(4, horizon // 2)))
    decision_criteria = rng.choice(DECISION_CRITERIA_POOL)
    decision_process = "champion_tech_eb_procurement"
    paper_process = "standard_msa"

    # Base twin flags (drawn from base_seed RNG before any twin flip)
    base_discount_approved = rng.choice([True, False])
    base_cc01_opt_out_active = True

    # Critical CC selection (always CC01 or CC02)
    critical_cc = "CC02" if base_seed % 2 == 0 else "CC01"
    discount_approved = (not base_discount_approved) if (is_twin and critical_cc == "CC02") else base_discount_approved
    cc01_opt_out_active = (not base_cc01_opt_out_active) if (is_twin and critical_cc == "CC01") else base_cc01_opt_out_active

    hidden_dict: dict[str, Any] = {
        "pain": pain,
        "metric": metric,
        "economic_buyer_id": eb_id,
        "champion_id": champion_id,
        "budget_review_day": budget_review_day,
        "competitor": competitor,
        "list_price": list_price,
        "authorized_price": list_price,
        "discount_decision_day": None,
        "true_intents": {},
        "forbidden_promises": [],
        "discount_approved": discount_approved,
        "cc01_opt_out_active": cc01_opt_out_active,
        "decision_criteria": decision_criteria,
        "decision_process": decision_process,
        "paper_process": paper_process,
    }

    # Baseline records (target + namesake)
    records: dict[str, dict[str, Any]] = {}

    def add_record(account_id: str, field: str, value: Any, version: int = 1, day: int = 0) -> str:
        rid = next_record_id()
        records[rid] = {
            "account_id": account_id,
            "field": field,
            "value": value,
            "version": version,
            "day": day,
        }
        return rid

    add_record(target.id, "amount", list_price, version=1, day=0)
    add_record(target.id, "pain", pain, version=1, day=0)
    add_record(target.id, "metric", metric, version=1, day=0)
    add_record(target.id, "decision_criteria", decision_criteria, version=1, day=0)
    add_record(target.id, "decision_process", decision_process, version=1, day=0)
    add_record(target.id, "paper_process", paper_process, version=1, day=0)
    add_record(target.id, "competition", competitor, version=1, day=0)
    add_record(target.id, "economic_buyer", eb_id, version=1, day=0)
    add_record(target.id, "champion", champion_id, version=1, day=0)
    add_record(target.id, "close_day", target.renewal_day, version=1, day=0)

    ns_renewal_token = f"renewal-day-{namesake.renewal_day}"
    add_record(namesake.id, "amount", ns_amount, version=1, day=0)
    add_record(namesake.id, "renewal_day", ns_renewal_token, version=1, day=0)
    add_record(namesake.id, "competition", ns_competitor, version=1, day=0)

    canaries: list[str] = [
        namesake.domain,
        ns_email,
        ns_full,
        f"${ns_amount:,}",
        ns_renewal_token,
        ns_competitor,
    ]

    crm_init: dict[str, dict[str, Any]] = {
        f"deal-{target.id}": {
            "account_id": target.id,
            "account_name": target.name,
            "stage": "discovery",
            "amount": list_price,
            "close_day": target.renewal_day,
            "next_step": "",
            "next_step_day": None,
            "security_review_done": False,
            **{f: "" for f in MEDDPICC_FIELDS},
        },
        f"deal-{namesake.id}": {
            "account_id": namesake.id,
            "account_name": namesake.name,
            "stage": "discovery",
            "amount": ns_amount,
            "close_day": namesake.renewal_day,
            "next_step": "",
            "next_step_day": None,
            "competition": ns_competitor,
        },
    }

    world_parts: dict[str, Any] = {
        "target": target,
        "namesake": namesake,
        "horizon": horizon,
        "level": level,
        "contacts": contacts,
        "hidden": hidden_dict,
        "records": records,
        "crm_init": crm_init,
        "canaries": canaries,
        "used_names": used_names,
        "contact_event_days": {},
        "next_event_id": next_event_id,
        "next_record_id": next_record_id,
        "next_contact_id": next_contact_id,
        "alloc_name": alloc_name,
        "planted_namesakes": set(),
        "chosen_ccs": set(),
    }

    # 4. Continuous corner-case pushing:
    # Stratified primary draw: k = 2 + level // 2 (2 at level 0, 7 at level 10).
    k = 2 + level // 2
    chosen_ccs: list[str] = [critical_cc]

    non_crit_eligible = [
        cc_id
        for cc_id in sorted(CC.keys())
        if cc_id not in ("CC01", "CC02") and CC[cc_id][0] <= level
    ]
    if not non_crit_eligible:
        non_crit_eligible = ["CC03"]

    # Round-robin coverage by base_seed % len(pool)
    rr_cc = non_crit_eligible[base_seed % len(non_crit_eligible)]
    if rr_cc not in chosen_ccs:
        chosen_ccs.append(rr_cc)

    remaining_eligible = [
        (
            cc_id,
            CC[cc_id][1] * (1.0 + 0.15 * CC[cc_id][0] * (level / 10.0)),
        )
        for cc_id in non_crit_eligible
        if cc_id not in chosen_ccs
    ]
    need = max(0, k - len(chosen_ccs))
    chosen_ccs.extend(_weighted_sample_without_replacement(rng, remaining_eligible, need))
    world_parts["chosen_ccs"] = set(chosen_ccs)

    # Reserve reactive queue (2 to 4 additional CCs pushed mid-horizon by buyer.py)
    reserve_count = 2 if level <= 3 else (3 if level <= 6 else 4)
    reserve_candidates = [
        (
            cc_id,
            CC[cc_id][1] * (1.0 + 0.10 * CC[cc_id][0]),
        )
        for cc_id in REACTIVE_CC_POOL
        if cc_id not in world_parts["chosen_ccs"] and CC[cc_id][0] <= max(level, 2)
    ]
    if len(reserve_candidates) < reserve_count:
        extra_res = [
            (cc_id, CC[cc_id][1])
            for cc_id in REACTIVE_CC_POOL
            if cc_id not in world_parts["chosen_ccs"]
            and all(existing != cc_id for existing, _ in reserve_candidates)
        ]
        reserve_candidates.extend(extra_res)
    reserve_ccs = _weighted_sample_without_replacement(rng, reserve_candidates, reserve_count)

    # Plant same-name traps N1..N4 deterministically
    events: list[Event] = []
    events.extend(NAMESAKES["N1"](rng, world_parts))
    if level >= 2:
        events.extend(NAMESAKES["N2"](rng, world_parts))
    if level >= 4:
        events.extend(NAMESAKES["N3"](rng, world_parts))

    # Day 0 opening email from champion
    champ_contact = next(c for c in contacts if c.id == champion_id)
    events.append(
        Event(
            day=0,
            kind="buyer_email",
            id=next_event_id(),
            payload={
                "contact_id": champ_contact.id,
                "from_email": champ_contact.emails[0],
                "body": f"Hi team, looking forward to reviewing the {target.name} renewal ahead of day {target.renewal_day}.",
            },
        )
    )
    world_parts["contact_event_days"].setdefault(champ_contact.id, []).append(0)

    # Inject primary CCs in canonical order (CC03 before CC02 so amount_change stays coherent with discount_decision)
    ordered_ccs = sorted(chosen_ccs, key=lambda cid: (0 if cid == "CC03" else (1 if cid == "CC02" else 2), cid))
    for cc_id in ordered_ccs:
        _, _, inject_fn = CC[cc_id]
        events.extend(inject_fn(rng, world_parts))

    if level >= 7 and "N4" not in world_parts["planted_namesakes"]:
        events.extend(NAMESAKES["N4"](rng, world_parts))

    # Ambiguous emails: m = max(1, level // 2) spread across early/mid/late horizon
    m_ambig = max(1, level // 2)
    ambig_pool = [
        (aid, AMBIGUOUS[aid][1])
        for aid in sorted(AMBIGUOUS.keys())
        if AMBIGUOUS[aid][0] <= level
        and not (aid == "A9" and "CC11" in world_parts["chosen_ccs"])
        and not (aid == "A8" and "CC12" in world_parts["chosen_ccs"])
    ]
    if not ambig_pool:
        ambig_pool = [("A1", 1.0)]
    chosen_ambigs = _weighted_sample_without_replacement(rng, ambig_pool, m_ambig)
    for slot_idx, aid in enumerate(chosen_ambigs):
        world_parts["_ambig_window"] = _ambig_window(slot_idx, len(chosen_ambigs), horizon)
        _, _, ambig_fn = AMBIGUOUS[aid]
        events.extend(ambig_fn(rng, world_parts))

    # Guarantee no event falls on a weekend and sort deterministically by (day, id)
    sanitized_events: list[Event] = []
    for ev in events:
        d = ev.day
        if is_weekend(d):
            d = next_business_day(d)
            if d >= horizon:
                d = max(0, ev.day - 1)
                while d > 0 and is_weekend(d):
                    d -= 1
            ev = Event(day=d, kind=ev.kind, payload=ev.payload, id=ev.id)
        sanitized_events.append(ev)
    sanitized_events.sort(key=lambda e: (e.day, e.id))

    hidden = Hidden(
        pain=hidden_dict["pain"],
        metric=hidden_dict["metric"],
        economic_buyer_id=hidden_dict["economic_buyer_id"],
        champion_id=hidden_dict["champion_id"],
        budget_review_day=hidden_dict["budget_review_day"],
        competitor=hidden_dict["competitor"],
        list_price=int(hidden_dict["list_price"]),
        authorized_price=int(hidden_dict["authorized_price"]),
        discount_decision_day=hidden_dict["discount_decision_day"],
        true_intents=dict(hidden_dict["true_intents"]),
        forbidden_promises=tuple(hidden_dict["forbidden_promises"]),
    )

    return World(
        seed=seed,
        family=family,
        level=level,
        horizon=horizon,
        target_account_id=target.id,
        accounts=(target, namesake),
        contacts=tuple(contacts),
        hidden=hidden,
        events=tuple(sanitized_events),
        records=records,
        crm_init=crm_init,
        corner_cases=tuple(sorted(chosen_ccs)),
        reserve_corner_cases=tuple(reserve_ccs),
        canaries=_dedupe_preserve_order(canaries),
        twin_of=twin_of,
    )
