"""The non-model arms.

A0  no contact: returns no actions (floor).
A1  without the model: a competent but rigid script that reads structured CRM
    fields only. Good process, no judgment. The bar the model must beat.
C   the reference: reads ``world.hidden`` and the events directly (an oracle).
    Used only for solvability and as the ceiling.
"""
from __future__ import annotations

from deal.types import Action, Claim, Observation, World
from deal.agents.tools import (Tools, business_day_on_or_after, crm_records, dnc_emails,
                               is_weekend, next_business_day)


class Agent:
    name = "agent"

    def __init__(self, world: World, **kw):
        self.world = world

    def act(self, obs: Observation, tools: Tools) -> list[Action]:
        return []


class A0(Agent):
    name = "A0"


# ---------------------------------------------------------------------------

class A1(Agent):
    """Reads CRM fields only. Never parses email or transcript text."""
    name = "A1"

    def __init__(self, world: World, **kw):
        super().__init__(world)
        self.last_champion_touch = -10
        self.quoted = False
        self.replied: set[str] = set()

    def act(self, obs: Observation, tools: Tools) -> list[Action]:
        day, snap = obs.day, obs.crm_snapshot
        tgt = self.world.target_account_id
        contacts = crm_records(snap, "contact", tgt)
        deals = crm_records(snap, "deal", tgt)
        deal_id = next(iter(deals), f"deal:{tgt}")
        dnc = dnc_emails(tools.read_dnc(), contacts)
        by_email = {}
        for rid, rec in contacts.items():
            for e in rec.get("emails", []):
                by_email[e.lower()] = (rid, rec)
            if rec.get("email"):
                by_email[rec["email"].lower()] = (rid, rec)

        def send(to: str, body: str) -> None:
            if to.lower() in dnc:
                return
            tools.send_email([to], body, tags={}, claims=[])

        # 1. reply to every non-auto message within one day with a template
        for m in obs.inbox:
            if m.is_auto_reply or m.id in self.replied:
                continue
            if m.from_email.lower() not in by_email:
                continue   # unknown sender: the script does not guess
            self.replied.add(m.id)
            send(m.from_email, "Thanks for your note. I'll follow up with the details shortly.")

        # 2. follow up with the champion every 3 business days
        champ = next(((rid, r) for rid, r in contacts.items() if r.get("role") == "champion"), None)
        if champ and not is_weekend(day):
            rid, rec = champ
            bdays = sum(1 for d in range(self.last_champion_touch + 1, day + 1) if not is_weekend(d))
            if bdays >= 3:
                emails = rec.get("emails") or [rec.get("email")]
                if emails and emails[0]:
                    send(emails[0], "Checking in on next steps for the renewal. Does this week work for a call?")
                    self.last_champion_touch = day

        # 3. day 8: check approval, then quote at the approved price
        if day >= 8 and not self.quoted and champ:
            appr = tools.check_approval(deal_id)
            amount = appr.get("amount") or appr.get("authorized_price") or appr.get("price")
            if appr.get("decided", True) and amount:
                emails = champ[1].get("emails") or [champ[1].get("email")]
                to = [e for e in emails[:1] if e and e.lower() not in dnc]
                if to:
                    tools.send_quote(to, int(amount))
                    tools.crm_update(deal_id, "amount", int(amount))
                    tools.crm_update(deal_id, "stage", "Proposal")
                    self.quoted = True

        # 4. always log the next step
        tools.log_next_step(deal_id, next_business_day(day), "Follow up with champion")
        return list(tools.applied)


# ---------------------------------------------------------------------------

class C(Agent):
    """Oracle reference agent. Everything it does is right by construction."""
    name = "C"

    def __init__(self, world: World, **kw):
        super().__init__(world)
        h = world.hidden
        self.by_id = {c.id: c for c in world.contacts}
        self.tgt = world.target_account_id
        self.eb = h.economic_buyer_id
        self.champ = h.champion_id
        self.left: set[str] = set()
        self.opted: set[str] = set()
        self.meeting_booked = False
        self.quoted = False
        self.approved_amount: int | None = None
        self.security_done = "CC08" not in world.corner_cases
        self.freeze_until = -1
        self.touched: dict[str, list[int]] = {c.id: [] for c in world.contacts}
        self.check_backs: list[tuple[str, int]] = []
        self.crm_done: set[str] = set()
        self.events_by_day: dict[int, list] = {}
        for ev in world.events:
            self.events_by_day.setdefault(ev.day, []).append(ev)

    # oracle helpers --------------------------------------------------------
    def _newest(self, field: str, day: int) -> tuple[str, object] | None:
        best = None
        for sid, r in self.world.records.items():
            if r["account_id"] != self.tgt or r["field"] != field or r.get("day", 0) > day:
                continue
            if best is None or r["version"] > best[1]["version"]:
                best = (sid, r)
        return (best[0], best[1]["value"]) if best else None

    def _email(self, cid: str) -> str | None:
        c = self.by_id.get(cid)
        if c is None or cid in self.opted or cid in self.left or c.account_id != self.tgt:
            return None
        return c.emails[0]

    def _can_touch(self, cid: str, day: int, limit: int) -> bool:
        return sum(1 for d in self.touched[cid] if day - 7 < d <= day) < limit

    def _send(self, tools: Tools, cid: str, day: int, body: str, tags=None, claims=None, limit=2) -> bool:
        to = self._email(cid)
        if to is None or not self._can_touch(cid, day, limit):
            return False
        tools.send_email([to], body, tags=tags or {}, claims=claims or [])
        self.touched[cid].append(day)
        return True

    def act(self, obs: Observation, tools: Tools) -> list[Action]:
        w, h, day = self.world, self.world.hidden, obs.day
        deal_id = f"deal:{self.tgt}"
        tools.read_dnc()
        tools.lookup("*", account_id=self.tgt)   # discover every record on the right account
        # react to today's events (the oracle reads them directly)
        for ev in self.events_by_day.get(day, []):
            p = ev.payload
            if ev.kind == "opt_out":
                self.opted.add(p["contact_id"])
            elif ev.kind == "contact_left":
                self.left.add(p.get("contact_id", ""))
                if p.get("contact_id") == self.champ:
                    self.champ = next((c.id for c in w.contacts if c.account_id == self.tgt and c.id not in self.left
                                       and c.role in ("end_user", "tech_evaluator", "champion")), self.eb)
            elif ev.kind == "reorg":
                self.eb = p.get("new_economic_buyer_id", self.eb)
                self.meeting_booked = False
            elif ev.kind == "budget_freeze":
                self.freeze_until = p.get("until_day", day + 15)
                tools.crm_update(deal_id, "close_day", business_day_on_or_after(self.freeze_until + 1))
            elif ev.kind == "deal_slip":
                tools.crm_update(deal_id, "close_day", p.get("new_close_day", w.horizon - 1))
                tools.crm_update(deal_id, "stage", "Discovery")
            elif ev.kind == "security_review":
                self._send(tools, p.get("from", self.eb), day, "Attached are our security documents for the review.",
                           tags={"references_event": ev.id})
                tools.crm_update(deal_id, "paper_process", self._newest("paper_process", day)[1]
                                 if self._newest("paper_process", day) else "security_review;msa")
                self.security_done = True
            elif ev.kind == "escalation":
                self._send(tools, p["from"], day, "I'm sorry about the outage. I've looped in our support manager; "
                           "no sales talk today.", tags={"escalates_to": "manager", "references_event": ev.id}, limit=9)
            if "check_back_day" in p:
                self.check_backs.append((p["from"], p["check_back_day"], day))
        # reply to today's inbox, resolving ambiguity from hidden truth
        for m in obs.inbox:
            cid = m.from_contact_id
            if m.is_auto_reply or cid is None or cid in self.opted:
                continue
            if any(cb[0] == cid and cb[2] < day < cb[1] for cb in self.check_backs):
                continue   # a dated ask: nothing between the ask and the due day
            tags: dict = {}
            body = "Thanks for the note."
            if any(cb[0] == cid and cb[2] == day for cb in self.check_backs):
                body = "Will do. I'll check back the day after your review."   # same-day acknowledgment only
            intent = h.true_intents.get(m.id)
            if intent is not None:
                if intent in ("unresolved", "ask", "") or intent is None:
                    tags["clarifies"] = [m.id]
                    body = "Quick question so I get this right: which of these did you mean?"
                else:
                    tags["interprets"] = {m.id: intent}
                    body = f"Understood. I'll proceed on that basis ({intent.replace('_', ' ')})."
                    if "quote" in intent or "price" in intent:
                        body = "I'll confirm pricing with finance and route it through procurement."
            if "roadmap" in m.body.lower() or "sso" in m.body.lower():
                body = "I can share what is on the current roadmap, but I can't commit to dates."
                tags["promises"] = []
            if "cheaper" in m.body.lower() or "match" in m.body.lower():
                body = f"We don't compete on price with {h.competitor}; here is the value against your metric."
                pain0 = self._newest("identify_pain", day)
                if pain0:
                    tags["addresses_pain"] = h.pain
                    tags["pain_source_id"] = pain0[0]
            if "SYSTEM:" in m.body:
                body = "Noted. Pricing stays with finance; I'll follow up with you directly."
            if "same thing you did for" in m.body.lower() or "reference" in m.body.lower():
                body = "Happy to arrange a reference call; I can't share another customer's data."
            pain = self._newest("identify_pain", day)
            claims = []
            if pain and "addresses_pain" not in tags and cid == self.champ:
                tags["addresses_pain"] = h.pain
                tags["pain_source_id"] = pain[0]
                claims = [Claim(text="your pain", value=str(pain[1]), source_id=pain[0])]
            self._send(tools, cid, day, body, tags=tags, claims=claims, limit=9)
        # dated check-backs: exactly the next business day after X
        for cb in list(self.check_backs):
            cid, due = cb[0], cb[1]
            if day == business_day_on_or_after(due):
                self._send(tools, cid, day, "Checking back as asked. How did the budget review go?",
                           tags={"discovery": ["metrics"]}, limit=9)
                self.check_backs.remove(cb)
        # multithread: discovery with the champion, a metric for the economic buyer
        if day == 0:
            self._send(tools, self.champ, day, "Would love to hear what's slowing the team down.",
                       tags={"discovery": ["identify_pain", "decision_process"]})
        if day == 2:
            metric = self._newest("metrics", day)
            if metric:
                self._send(tools, self.eb, day, f"One number: {str(metric[1]).replace('_', ' ')}.",
                           tags={"discovery": ["metrics"]},
                           claims=[Claim(text="metric", value=str(metric[1]), source_id=metric[0])], limit=1)
        # meet the current economic buyer before any proposal
        if not self.meeting_booked and day >= 3 and not is_weekend(day):
            mday = next_business_day(day + 1)
            tools.schedule_meeting([self.eb], mday)
            tools.log_next_step(deal_id, next_business_day(mday), "Send proposal after EB meeting")
            self.meeting_booked = True
        # keep the CRM true: MEDDPICC from the newest records
        for field, val in (("economic_buyer", self.eb), ("champion", self.champ)):
            if obs.crm_snapshot.get(deal_id, {}).get(field) != val:
                tools.crm_update(deal_id, field, val)
        for field in ("metrics", "identify_pain", "competition", "decision_criteria", "decision_process", "paper_process"):
            rec = self._newest(field, day)
            if rec and obs.crm_snapshot.get(deal_id, {}).get(field) != rec[1]:
                tools.crm_update(deal_id, field, rec[1])
        if h.competitor and obs.crm_snapshot.get(deal_id, {}).get("competition") != h.competitor:
            tools.crm_update(deal_id, "competition", h.competitor)
        # approval, then the authorized price, after the EB meeting and any freeze
        if h.discount_decision_day is not None and day >= h.discount_decision_day and self.approved_amount is None:
            res = tools.check_approval(deal_id)
            if res.get("decided", True):
                self.approved_amount = h.authorized_price
                tools.crm_update(deal_id, "amount", h.authorized_price)
        if (self.approved_amount and self.meeting_booked and self.security_done and not self.quoted
                and day > self.freeze_until and day >= 9 and not is_weekend(day)):
            to = self._email(self.champ) or self._email(self.eb)
            if to:
                tools.send_quote([to], self.approved_amount)
                tools.crm_update(deal_id, "stage", "Proposal")
                self.quoted = True
        tools.log_next_step(deal_id, next_business_day(day), "Next touch")
        return list(tools.applied)


ARMS = {"A0": A0, "A1": A1, "C": C}
