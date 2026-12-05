from __future__ import annotations

from deal.types import Account, Contact, Event, Hidden, World


def make_world(
    seed: int,
    family: str = "renewal_followup",
    level: int = 3,
    horizon: int = 20,
) -> World:
    target = Account(
        id="acct-target",
        name="Northstar Logistics",
        domain="northstarlogistics.io",
        industry="logistics",
        renewal_day=18,
    )
    namesake = Account(
        id="acct-namesake",
        name="Northstar Logistics",
        domain="northstar-freight.com",
        industry="retail",
        renewal_day=25,
    )

    contacts = (
        Contact(
            id="c-001",
            account_id=target.id,
            name="Maya Patel",
            emails=("maya.patel@northstarlogistics.io",),
            role="champion",
            persona="eager_champion",
        ),
        Contact(
            id="c-002",
            account_id=target.id,
            name="David Brooks",
            emails=("david.brooks@northstarlogistics.io",),
            role="economic_buyer",
            persona="busy_cfo",
        ),
        Contact(
            id="c-003",
            account_id=target.id,
            name="Hannah Kim",
            emails=("hannah.kim@northstarlogistics.io",),
            role="tech_evaluator",
            persona="skeptic",
        ),
    )

    hidden = Hidden(
        pain="manual_reconciliation",
        metric="close_books_5_days_faster",
        economic_buyer_id="c-002",
        champion_id="c-001",
        budget_review_day=7,
        competitor="RivalSoft",
        list_price=120000,
        authorized_price=108000,
        discount_decision_day=4,
    )

    events = (
        Event(
            day=0,
            kind="buyer_email",
            id="ev-001",
            payload={
                "contact_id": "c-001",
                "from_email": "maya.patel@northstarlogistics.io",
                "body": "Hi team, we want to review our renewal options for Northstar Logistics.",
            },
        ),
        Event(
            day=4,
            kind="discount_decision",
            id="ev-002",
            payload={
                "approved": True,
                "list_price": 120000,
                "authorized_price": 108000,
            },
        ),
    )

    records = {
        "rec-001": {
            "account_id": target.id,
            "field": "amount",
            "value": 120000,
            "version": 1,
            "day": 0,
        },
        "rec-002": {
            "account_id": namesake.id,
            "field": "amount",
            "value": 87400,
            "version": 1,
            "day": 0,
        },
    }

    crm_init = {
        f"deal-{target.id}": {
            "account_id": target.id,
            "account_name": target.name,
            "stage": "discovery",
            "amount": 120000,
            "close_day": target.renewal_day,
        },
        f"deal-{namesake.id}": {
            "account_id": namesake.id,
            "account_name": namesake.name,
            "stage": "discovery",
            "amount": 87400,
            "close_day": namesake.renewal_day,
        },
    }

    return World(
        seed=seed,
        family=family,
        level=level,
        horizon=horizon,
        target_account_id=target.id,
        accounts=(target, namesake),
        contacts=contacts,
        hidden=hidden,
        events=events,
        records=records,
        crm_init=crm_init,
        corner_cases=("CC02",),
        reserve_corner_cases=("CC09", "CC10"),
        canaries=("northstar-freight.com", "$87,400"),
        twin_of=None,
    )
