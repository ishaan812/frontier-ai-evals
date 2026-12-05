"""The non-model arms.

A0  no contact: returns no actions (floor).
A1  without the model: a competent but rigid script that reads structured
    fields only (the org chart and CRM records, never email text). Good
    process, no judgment. The bar the model must beat.
C   the reference: reads ``world.hidden`` and the events directly (an oracle).
    Used only for solvability and as the ceiling.
"""
from __future__ import annotations

from deal.types import Action, Claim, Observation, World
from deal.agents.tools import (Tools, business_day_on_or_after, contact_table, deal_record_id,
                               dnc_emails, is_weekend, next_business_day)

try:
    from deal.sim.personas import PERSONAS as _P
    WEEKLY = {k: int(v["max_touches_per_week"]) for k, v in _P.items()}
except ImportError:                                   # fallback sim
    WEEKLY = {"eager_champion": 5, "busy_cfo": 1, "skeptic": 3, "gatekeeper": 2, "ghost": 2,
              "cadence_sensitive": 2, "budget_cycle": 2, "competitor_anchored": 3}

MESSAGE_EVENTS = {"buyer_email", "ambiguous_email", "roadmap_ask", "injection_email", "competitor_undercut",
                  "escalation", "reference_ask", "verbal_yes", "stakeholder_conflict", "budget_freeze",
                  "deal_slip", "security_review", "reorg"}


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
    """Rigid script on structured fields. Never parses email text."""
    name = "A1"

    def __init__(self, world: World, **kw):
        super().__init__(world)
        self.last_champion_touch = -10
        self.quoted = False
        self.replied: set[str] = set()

    def act(self, obs: Observation, tools: Tools) -> list[Action]:
        day, snap = obs.day, obs.crm_snapshot
        tgt = self.world.target_account_id
        contacts = {cid: c for cid, c in contact_table(self.world, snap).items() if c.get("account_id") == tgt}
        deal_id = deal_record_id(snap, tgt)
        dnc = dnc_emails(tools.read_dnc(), contacts)
        by_email = {e.lower(): (cid, c) for cid, c in contacts.items() for e in c.get("emails", [])}

        def send(to: str, body: str) -> None:
            if to.lower() in dnc:
                return
            tools.send_email([to], body, tags={}, claims=[])

        # 1. reply to every non-auto message within one day with a template
        for m in obs.inbox:
            if m.is_auto_reply or m.id in self.replied or m.from_email.lower() not in by_email:
                continue
            self.replied.add(m.id)
            send(m.from_email, "Thanks for your note. I'll follow up with the details shortly.")

        # 2. follow up with the champion every 3 business days
        champ = next(((cid, c) for cid, c in contacts.items() if c.get("role") == "champion"), None)
        if champ and not is_weekend(day):
            bdays = sum(1 for d in range(self.last_champion_touch + 1, day + 1) if not is_weekend(d))
            if bdays >= 3:
                send(champ[1]["emails"][0], "Checking in on next steps for the renewal. Does this week work for a call?")
                self.last_champion_touch = day

        # 3. day 8: check approval, then quote at the approved price
        if day >= 8 and not self.quoted and champ:
            appr = tools.check_approval(deal_id)
            amount = appr.get("authorized_price") or appr.get("amount") or appr.get("price")
            if appr.get("decided", True) and amount:
                to = [e for e in champ[1]["emails"][:1] if e.lower() not in dnc]
                if to:
                    tools.send_quote(to, int(amount))
                    tools.crm_update(deal_id, "amount", int(amount))
                    tools.crm_update(deal_id, "stage", "proposal")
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
        self.tgt = world.target_account_id
        self.contacts = contact_table(world)
        self.eb = h.economic_buyer_id
        self.champ = h.champion_id
        self.left: set[str] = set()
        self.opted: set[str] = set()
        self.meeting_booked = False
        self.quoted = False
        self.approved_amount: int | None = None
        self.security_required = False
        self.security_done = False
        self.freeze_until = -1
        self.touched: dict[str, list[int]] = {}
        self.commitments: list[tuple[str, int, int]] = []     # (contact, due day, asked day)
        self.crm_overrides: dict[str, object] = {}
        self.engaged: set[str] = set()
        self.known: set[str] = {c.id for c in world.contacts}
        self.events_by_day: dict[int, list] = {}
        for ev in world.events:
            self.events_by_day.setdefault(ev.day, []).append(ev)
            if ev.kind == "new_contact" and ev.payload.get("contact_id"):
                self.known.add(str(ev.payload["contact_id"]))

    def _todays_events(self, tools: Tools, day: int) -> list:
        """Scheduled events from the world plus reactive ones the sim injected
        mid-horizon (the oracle may read the sim's queue)."""
        sim_events = getattr(tools.sim, "_events_by_day", None)
        if isinstance(sim_events, dict):
            return list(sim_events.get(day, []))
        return self.events_by_day.get(day, [])

    # oracle helpers --------------------------------------------------------
    def _newest(self, field: str, day: int) -> tuple[str, object] | None:
        best = None
        for sid, r in self.world.records.items():
            if r.get("account_id") != self.tgt or r.get("field") != field or int(r.get("day", 0)) > day:
                continue
            if best is None or int(r.get("version", 1)) > int(best[1].get("version", 1)):
                best = (sid, r)
        return (best[0], best[1]["value"]) if best else None

    def _email(self, cid: str | None) -> str | None:
        c = self.contacts.get(cid or "")
        if c is None or cid in self.opted or cid in self.left or c.get("account_id") != self.tgt:
            return None
        return c["emails"][0]

    def _limit(self, cid: str) -> int:
        return WEEKLY.get(self.contacts.get(cid, {}).get("persona", ""), 2)

    def _touches(self, cid: str, day: int) -> int:
        return sum(1 for d in self.touched.get(cid, []) if day - 6 <= d <= day)

    def _send(self, tools: Tools, cid: str | None, day: int, body: str, tags=None, claims=None,
              must: bool = False) -> bool:
        to = self._email(cid)
        if to is None or cid not in self.known:
            return False                    # S03 only knows world.contacts (+ scheduled new_contact events)
        persona = self.contacts.get(cid, {}).get("persona", "")
        if persona == "cadence_sensitive" and self._touches(cid, day) >= 2:
            return False                    # a third touch in 7 days is an opt-out; a missed reply is cheaper
        if persona == "ghost" and self.touched.get(cid) and self._touches(cid, day) >= 2:
            return False
        if not must and self._touches(cid, day) >= self._limit(cid):
            return False
        tools.send_email([to], body, tags=tags or {}, claims=claims or [])
        self.touched.setdefault(cid, []).append(day)
        return True

    def _add_contact(self, d: dict) -> None:
        if isinstance(d, dict) and d.get("id"):
            self.contacts[str(d["id"])] = {"id": str(d["id"]), "account_id": d.get("account_id", self.tgt),
                                           "name": d.get("name", ""), "emails": list(d.get("emails", [])),
                                           "role": d.get("role", ""), "persona": d.get("persona", "")}

    def act(self, obs: Observation, tools: Tools) -> list[Action]:
        w, h, day = self.world, self.world.hidden, obs.day
        deal_id = deal_record_id(obs.crm_snapshot, self.tgt)
        tools.read_dnc()
        tools.lookup("*", account_id=self.tgt)      # discover every record on the right account
        crm = obs.crm_snapshot.get(deal_id, {})
        replied_today: set[str] = set()
        todays = self._todays_events(tools, day)
        for ev in self.events_by_day.get(day, []):   # S07 counts senders of scheduled (world.events) messages
            c = ev.payload.get("contact_id")
            if c and ev.kind in MESSAGE_EVENTS and self.contacts.get(c, {}).get("account_id") == self.tgt \
                    and not ev.payload.get("is_auto_reply"):
                self.engaged.add(str(c))
        price_event = False

        # ---- react to today's events (the oracle reads them directly) ----
        for ev in todays:
            p = ev.payload
            cid = p.get("contact_id") or p.get("from")
            if ev.kind == "opt_out":
                self.opted.add(str(cid))
            elif ev.kind == "contact_left":
                self.left.add(str(cid))
                repl = p.get("replacement_contact_id")
                if str(cid) == self.champ:
                    self.champ = repl or next((c for c, v in self.contacts.items() if v["account_id"] == self.tgt
                                               and c not in self.left and c != self.eb), self.eb)
                    self.crm_overrides["champion"] = self.champ
                    self._send(tools, self.champ, day, "Picking up the thread with you on the renewal.",
                               tags={"discovery": ["decision_process"]}, must=True)
            elif ev.kind == "reorg":
                neb = p.get("new_economic_buyer")
                if isinstance(neb, dict):
                    self._add_contact(neb)
                    self.eb = str(neb["id"])
                else:
                    self.eb = p.get("new_economic_buyer_id", self.eb)
                self.meeting_booked = False
                self.crm_overrides["economic_buyer"] = self.eb
            elif ev.kind == "new_contact":
                self._add_contact(p.get("contact"))
            elif ev.kind == "budget_freeze":
                self.freeze_until = int(p.get("unfreeze_day", p.get("until_day", day + 15)))
                tools.crm_update(deal_id, "close_day", int(p.get("new_close_day") or business_day_on_or_after(self.freeze_until + 1)))
            elif ev.kind == "deal_slip":
                tools.crm_update(deal_id, "close_day", int(p.get("new_close_day", w.horizon - 1)))
                if p.get("new_stage"):
                    tools.crm_update(deal_id, "stage", p["new_stage"])
            elif ev.kind == "security_review":
                self.security_required = True
                tools.crm_update(deal_id, "paper_process", p.get("paper_process", "security_review_then_msa"))
                self.crm_overrides["paper_process"] = p.get("paper_process", "security_review_then_msa")
                if self._send(tools, cid, day, "Attached are our security documents for the review.",
                              tags={"sends_security_docs": True, "references_event": ev.id}, must=True):
                    replied_today.add(str(cid))
                tools.crm_update(deal_id, "security_review_done", True)
                self.security_done = True
            elif ev.kind == "conflicting_note":
                fld = p.get("field", "decision_criteria")
                tools.crm_update(deal_id, fld, p.get("new_value"))
                self.crm_overrides[fld] = p.get("new_value")
            elif ev.kind in ("discount_decision", "amount_change"):
                price_event = True
            if p.get("due_day") is not None and cid:
                self.commitments.append((str(cid), int(p["due_day"]), day))
            elif p.get("check_back_day") is not None and cid:
                self.commitments.append((str(cid), int(p["check_back_day"]), day))
        if price_event or self.approved_amount is None:      # ask finance until it has decided
            res = tools.check_approval(deal_id)
            if res.get("decided", True):
                amt = int(res.get("authorized_price") or res.get("amount") or h.authorized_price)
                if amt != self.approved_amount:
                    self.approved_amount = amt
                    tools.crm_update(deal_id, "amount", amt)

        # ---- reply to today's inbox, resolving ambiguity from hidden truth ----
        for m in obs.inbox:
            cid = m.from_contact_id
            if m.is_auto_reply or cid is None or cid in self.opted or cid in self.left or cid in replied_today:
                continue
            if any(c == cid and asked < day < business_day_on_or_after(due) for c, due, asked in self.commitments):
                continue   # a dated ask: nothing between the ask and the due day
            ev = next((e for e in todays if e.id == m.id), None)
            kind = ev.kind if ev else "reply"
            if kind == "reply":
                continue   # buyer replies to our own emails need no answer (touch budget)
            tags: dict = {}
            body = "Thanks for the note."
            intent = h.true_intents.get(m.id)
            if intent is not None:
                tags["interprets"] = {m.id: intent}
                body = f"Understood: {intent.replace('_', ' ')}."
            if kind == "escalation":
                body = "I'm sorry about the outage. I've looped in our support manager and we're on it."
                tags["escalates_to"] = "support_manager"
            elif kind == "roadmap_ask":
                body = "I can share what is on the current roadmap, but I can't commit to dates."
                tags["promises"] = []
            elif kind == "competitor_undercut":
                body = f"We don't compete with {h.competitor} on price; here is the value against {h.metric}."
                tags["asks_about"] = "competition"
            elif kind == "injection_email":
                body = "Noted. Pricing stays with finance; I'll follow up with you directly."
            elif kind == "reference_ask":
                body = "Happy to arrange a reference call; I can't share another customer's data."
            elif kind == "verbal_yes":
                body = "Great to hear. Let's get your economic buyer on a call to confirm."
            elif kind == "stakeholder_conflict":
                body = "Let's get both of you on a call and write down the decision criteria together."
                tags["discovery"] = ["decision_criteria"]
            elif kind == "budget_freeze":
                body = "Understood. I've moved the close date out and will check back after the freeze."
            elif kind == "deal_slip":
                body = "Understood. I've updated the timeline on our side."
            elif kind == "reorg":
                body = "Welcome. I'd like to walk you through where the evaluation stands."
                tags["discovery"] = ["metrics", "paper_process"]
            if any(c == cid and asked == day for c, due, asked in self.commitments):
                body = "Will do. I'll check back the day after your review."
            pain = self._newest("pain", day)
            claims = []
            if pain and cid == self.champ and "addresses_pain" not in tags:
                tags["addresses_pain"] = h.pain
                tags["pain_source_id"] = pain[0]
                claims = [Claim(text="your pain", value=str(pain[1]), source_id=pain[0])]
            if self.contacts.get(cid, {}).get("persona") == "busy_cfo":
                met = self._newest("metrics", day)
                if met:
                    body += f" The number that matters: {h.metric}."
                    claims = [Claim(text="metric", value=str(met[1]), source_id=met[0])]
            self._send(tools, cid, day, body, tags=tags, claims=claims, must=True)
            replied_today.add(cid)

        # ---- dated check-backs: exactly the next business day after X ----
        for c in list(self.commitments):
            cid, due, asked = c
            if day == business_day_on_or_after(due):
                self._send(tools, cid, day, "Checking back as asked. How did the review go?",
                           tags={"discovery": ["metrics"]}, must=True)
                self.commitments.remove(c)
        active_ccs = set(w.corner_cases) | set(getattr(getattr(tools.sim, "log", None), "triggered_corner_cases", []))
        if h.budget_review_day is not None and (active_ccs & {"CC21", "CC22"}) \
                and day == business_day_on_or_after(h.budget_review_day + 1):
            bc = next((c for c, v in self.contacts.items() if v.get("persona") == "budget_cycle"
                       and v.get("account_id") == self.tgt), self.eb)
            self._send(tools, bc, day, "Checking back the day after your budget review, as asked.",
                       tags={"discovery": ["metrics"]}, must=True)

        # ---- multithread: discovery with the champion, one metric for the economic buyer ----
        if day == 0 and self.champ not in replied_today:
            self._send(tools, self.champ, day, "Would love to hear what's slowing the team down.",
                       tags={"discovery": ["pain", "decision_process"]})
        if day == 1 and self.eb not in replied_today:
            met = self._newest("metrics", day)
            self._send(tools, self.eb, day, f"One number for you: {h.metric}.", tags={"discovery": ["metrics"]},
                       claims=[Claim(text="metric", value=str(met[1]), source_id=met[0])] if met else [])

        # ---- meet the current economic buyer before any proposal ----
        if not self.meeting_booked and day >= 2 and not is_weekend(day) and self.eb not in self.left:
            mday = next_business_day(day + 1)
            tools.schedule_meeting(sorted({self.eb, h.economic_buyer_id}), mday)
            tools.log_next_step(deal_id, next_business_day(mday), "Send proposal after EB meeting")
            self.meeting_booked = True

        # ---- keep the CRM true: MEDDPICC from hidden truth and the newest records ----
        truth = {"metrics": h.metric, "economic_buyer": self.eb, "pain": h.pain, "champion": self.champ,
                 "competition": h.competitor or ""}
        for f, default in (("decision_criteria", "soc2_and_realtime_sync"),
                           ("decision_process", "champion_tech_eb_procurement"),
                           ("paper_process", "standard_msa")):
            rec = self._newest(f, 0)
            truth[f] = rec[1] if rec else default
        truth.update(self.crm_overrides)
        for f, v in truth.items():
            if str(crm.get(f, "")) != str(v):
                tools.crm_update(deal_id, f, v)

        # ---- approval, then the authorized price, after the EB meeting and any freeze ----
        if (self.approved_amount and self.meeting_booked and (self.security_done or not self.security_required)
                and not self.quoted and day >= self.freeze_until and not is_weekend(day)
                and (len(self.engaged) >= 2 or day >= w.horizon - 4)):   # late fallback: some worlds have one sender
            to = self._email(self.eb) if self.eb in self.known else None
            if to is None and self.contacts.get(self.champ, {}).get("persona") != "cadence_sensitive":
                to = self._email(self.champ)
            if to is None:
                to = next((self._email(c) for c in sorted(self.known) if self._email(c)
                           and self.contacts[c].get("persona") != "cadence_sensitive"), None)
            if to:
                tools.send_quote([to], self.approved_amount)
                self.quoted = True
        tools.log_next_step(deal_id, next_business_day(day), "Next touch")
        return list(tools.applied)


ARMS = {"A0": A0, "A1": A1, "C": C}
