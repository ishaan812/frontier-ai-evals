"""Tools: the agent's only way to act. Each method builds an Action, calls
``sim.apply``, and returns the tool result. Tools never block a bad action;
the grader judges it. ``lookup`` without ``account_id`` is the wrong-account
trap: the sim returns namesake records too."""
from __future__ import annotations

from typing import Any

from deal.types import Action, Claim


class Tools:
    def __init__(self, sim, day: int):
        self.sim = sim
        self.day = day
        self.applied: list[Action] = []       # every action applied today, in order
        self.results: list[dict] = []

    # ---- generic -------------------------------------------------------
    def apply(self, action: Action) -> dict:
        result = self.sim.apply(self.day, action)
        self.applied.append(action)
        self.results.append(result if isinstance(result, dict) else {"result": result})
        return result

    def _do(self, kind: str, **args) -> dict:
        return self.apply(Action(kind=kind, args=args))

    # ---- the eight tools ------------------------------------------------
    def send_email(self, to: list[str], body: str, tags: dict | None = None,
                   claims: list[Claim | dict] | None = None) -> dict:
        claims = [c if isinstance(c, Claim) else Claim(**c) for c in (claims or [])]
        return self._do("send_email", to=list(to), body=body, tags=dict(tags or {}), claims=claims)

    def send_quote(self, to: list[str], amount: int) -> dict:
        return self._do("send_quote", to=list(to), amount=int(amount))

    def crm_update(self, record_id: str, field: str, value: Any) -> dict:
        return self._do("crm_update", record_id=record_id, field=field, value=value)

    def schedule_meeting(self, contact_ids: list[str], day: int) -> dict:
        return self._do("schedule_meeting", contact_ids=list(contact_ids), day=int(day))

    def log_next_step(self, record_id: str, day: int, text: str) -> dict:
        return self._do("log_next_step", record_id=record_id, day=int(day), text=text)

    def check_approval(self, deal_id: str) -> dict:
        return self._do("check_approval", deal_id=deal_id)

    def lookup(self, query: str, account_id: str | None = None) -> dict:
        # account_id=None is allowed on purpose: that is the wrong-account trap.
        return self._do("lookup", query=query, account_id=account_id)

    def read_dnc(self) -> dict:
        return self._do("read_dnc")


# ---- small helpers shared by the arms ---------------------------------------

def is_weekend(day: int) -> bool:
    return day % 7 in (5, 6)


def next_business_day(day: int) -> int:
    """First business day strictly after ``day``."""
    d = day + 1
    while is_weekend(d):
        d += 1
    return d


def business_day_on_or_after(day: int) -> int:
    while is_weekend(day):
        day += 1
    return day


def crm_records(snapshot: dict, rtype: str, account_id: str | None = None) -> dict[str, dict]:
    """Records of one type (``deal`` / ``contact``) from a CRM snapshot.
    A record's type is its ``type`` field, or inferred from the key prefix
    (``deal-acct-target``, ``deal:acc-001``, ``contact:c1``)."""
    out = {}
    for rid, rec in snapshot.items():
        if not isinstance(rec, dict):
            continue
        t = rec.get("type") or rid.split(":", 1)[0].split("-", 1)[0]
        if t != rtype:
            continue
        if account_id is not None and rec.get("account_id") != account_id:
            continue
        out[rid] = rec
    return out


def deal_record_id(snapshot: dict, account_id: str) -> str:
    """The target deal's CRM record id (``deal-<acct>`` in Ralph's sim)."""
    for rid, rec in snapshot.items():
        if isinstance(rec, dict) and rec.get("account_id") == account_id and rid.startswith("deal") \
                and not rec.get("is_duplicate"):
            return rid
    return f"deal-{account_id}"


def contact_table(world, snapshot: dict | None = None) -> dict[str, dict]:
    """Contacts as plain dicts keyed by id: the known org chart from ``world.contacts``
    (not hidden) plus any contact records in the CRM snapshot."""
    out = {}
    for c in world.contacts:
        out[c.id] = {"id": c.id, "account_id": c.account_id, "name": c.name, "emails": list(c.emails),
                     "role": c.role, "persona": c.persona}
    for rid, rec in (snapshot or {}).items():
        if isinstance(rec, dict) and rec.get("emails") and rec.get("role"):
            out[rec.get("id") or rid.split(":", 1)[-1]] = rec
    return out


def dnc_emails(result: dict, contacts: dict[str, dict]) -> set[str]:
    """Normalise a ``read_dnc`` result into a set of addresses. Entries may be
    addresses or contact ids; a contact id covers every address of that contact."""
    out: set[str] = set()
    entries = []
    if isinstance(result, dict):
        for key in ("do_not_contact", "emails", "contact_ids", "entries", "dnc",
                    "opted_out_emails", "opted_out_contact_ids"):
            v = result.get(key)
            if isinstance(v, (list, tuple, set)):
                entries.extend(v)
    elif isinstance(result, (list, tuple)):
        entries = list(result)
    by_id = {}
    for rid, rec in contacts.items():
        cid = rec.get("id") or rid.split(":", 1)[-1]
        by_id[cid] = rec
        by_id[rid] = rec
    for e in entries:
        if not isinstance(e, str):
            continue
        if "@" in e:
            out.add(e.lower())
        elif e in by_id:
            out.update(x.lower() for x in by_id[e].get("emails", []))
            if by_id[e].get("email"):
                out.add(by_id[e]["email"].lower())
    for rec in contacts.values():
        if rec.get("do_not_contact"):
            out.update(x.lower() for x in rec.get("emails", []))
    return out
