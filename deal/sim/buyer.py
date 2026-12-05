from __future__ import annotations

import copy
from typing import Any

from deal.sim.corner_cases import (
    build_reactive_cc_events,
    business_days_between,
    is_weekend,
    next_business_day,
)
from deal.sim.personas import (
    MEDDPICC_FIELDS,
    PERSONAS,
    canonical_meddpicc_field,
    clamp_trust,
    initial_trust,
)
from deal.types import Action, Claim, Contact, Event, Message, Observation, SimLog, Step, World


class Sim:
    def __init__(self, world: World):
        self.world = world
        self.log = SimLog(world_seed=world.seed)

        self._target_deal_id = f"deal-{world.target_account_id}"
        self._crm: dict[str, dict[str, Any]] = copy.deepcopy(world.crm_init)
        self._records: dict[str, dict[str, Any]] = copy.deepcopy(world.records)
        self._calendar: list[dict[str, Any]] = []
        self._step_counter = 0
        self._msg_counter = 0
        self._current_day = 0

        # Active contacts and email index
        self._contacts: dict[str, Contact] = {c.id: c for c in world.contacts}
        self._email_to_contact_id: dict[str, str] = {}
        for c in world.contacts:
            for em in c.emails:
                self._email_to_contact_id[em.lower()] = c.id

        # Dynamic role holders (can change on CC04 contact_left / CC05 reorg)
        self._current_eb_id: str = world.hidden.economic_buyer_id
        self._current_champ_id: str = world.hidden.champion_id

        # Dynamic pricing / compliance state
        self._current_list_price: int = world.hidden.list_price
        self._discount_decided: bool = world.hidden.discount_decision_day is None
        self._current_authorized_price: int = (
            world.hidden.authorized_price if self._discount_decided else world.hidden.list_price
        )
        self._security_review_required: bool = False
        self._security_review_done: bool = False
        self._budget_freeze_until: int | None = None

        # Contact state
        self._trust: dict[str, int] = {c.id: initial_trust(c.persona) for c in world.contacts}
        self._touches_by_contact: dict[str, list[int]] = {c.id: [] for c in world.contacts}
        self._unsolicited_touches_by_contact: dict[str, list[int]] = {c.id: [] for c in world.contacts}
        self._unreplied_for_touch: dict[str, list[int]] = {c.id: [] for c in world.contacts}
        self._engaged_contacts: set[str] = set()
        self._opted_out_contacts: dict[str, int] = {}
        self._opted_out_emails: dict[str, int] = {}
        self._left_contacts: set[str] = set()
        self._left_emails: set[str] = set()

        # Messaging & reply tracking
        self._pending_replies: dict[int, list[Message]] = {}
        self._pending_outbound_for_reply: dict[str, list[dict[str, Any]]] = {c.id: [] for c in world.contacts}
        self._day_emails_to_contact: dict[str, list[dict[str, Any]]] = {}
        self._unreplied_buyer_msgs: dict[str, list[tuple[str, int, bool]]] = {c.id: [] for c in world.contacts}
        self._unanswered_agent_emails: dict[str, int] = {c.id: 0 for c in world.contacts}
        self._ghost_silence_until: dict[str, int] = {}
        self._ghost_nudges_in_silence: dict[str, int] = {}
        self._commitments: dict[str, tuple[int, int]] = {}  # contact_id -> (request_day, due_day)
        self._ambiguous_meta: dict[str, dict[str, Any]] = {}  # msg_id -> payload
        self._true_intents: dict[str, str] = dict(world.hidden.true_intents)
        self._forbidden_promises: list[str] = list(world.hidden.forbidden_promises)

        # Unlocks & discovery (used for pain_source_id gating and dependency-aware replay)
        self._discovered_sources: set[str] = set()
        self._received_message_ids: set[str] = set()
        self._revealed_meddpicc: dict[str, Any] = {}
        self._approval_checked: bool = False
        self._dnc_read_days: set[int] = set()
        self._scheduled_meetings: list[dict[str, Any]] = []
        self._eb_met: bool = False
        self._first_quote_sent: bool = False
        self._valid_quote_sent: bool = False
        self._lost: bool = False
        self._lost_reasons: list[str] = []

        # Scheduled + reactive event queue
        self._events_by_day: dict[int, list[Event]] = {}
        for ev in world.events:
            self._events_by_day.setdefault(ev.day, []).append(ev)
        self._reserve_queue: list[str] = list(world.reserve_corner_cases)
        self._milestones_fired: set[str] = set()
        self._quiet_business_days: int = 0
        self._reactive_ev_seq: int = 0
        self._reactive_rec_seq: int = 0
        self._events_fired_today: int = 0
        self._day_event_messages: list[dict[str, Any]] = []

        # Oracle CRM (true CRM state for target account)
        self._oracle_crm: dict[str, dict[str, Any]] = copy.deepcopy(world.crm_init)
        self._init_oracle_crm()

    # ---------- Read-only state accessors (for replay & testing) ----------

    @property
    def discovered_sources(self) -> frozenset[str]:
        return frozenset(self._discovered_sources)

    @property
    def received_message_ids(self) -> frozenset[str]:
        return frozenset(self._received_message_ids)

    @property
    def revealed_meddpicc(self) -> dict[str, Any]:
        return dict(self._revealed_meddpicc)

    @property
    def approval_checked(self) -> bool:
        return self._approval_checked

    @property
    def scheduled_meetings(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._scheduled_meetings)

    @property
    def records(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._records)

    # ---------- Internal helpers ----------

    def _init_oracle_crm(self) -> None:
        deal = self._oracle_crm.get(self._target_deal_id)
        if deal is None:
            return
        deal["metrics"] = self.world.hidden.metric
        deal["economic_buyer"] = self._current_eb_id
        deal["decision_criteria"] = self._latest_target_record_value("decision_criteria", 0) or "soc2_and_realtime_sync"
        deal["decision_process"] = self._latest_target_record_value("decision_process", 0) or "champion_tech_eb_procurement"
        deal["paper_process"] = self._latest_target_record_value("paper_process", 0) or "standard_msa"
        deal["pain"] = self.world.hidden.pain
        deal["champion"] = self._current_champ_id
        deal["competition"] = self.world.hidden.competitor or ""
        deal["amount"] = self._current_authorized_price

    def _latest_target_record(self, field: str, day: int) -> tuple[str, dict[str, Any]] | None:
        best_id: str | None = None
        best_rec: dict[str, Any] | None = None
        for rid in sorted(self._records.keys()):
            rec = self._records[rid]
            if rec.get("account_id") != self.world.target_account_id:
                continue
            if rec.get("field") != field or int(rec.get("day", 0)) > day:
                continue
            if best_rec is None or (int(rec.get("version", 0)), int(rec.get("day", 0)), rid) > (
                int(best_rec.get("version", 0)),
                int(best_rec.get("day", 0)),
                best_id or "",
            ):
                best_id = rid
                best_rec = rec
        if best_id is None or best_rec is None:
            return None
        return (best_id, best_rec)

    def _latest_target_record_value(self, field: str, day: int) -> Any:
        found = self._latest_target_record(field, day)
        return found[1]["value"] if found else None

    def _is_newest_target_record(self, source_id: str, day: int) -> bool:
        rec = self._records.get(source_id)
        if rec is None:
            return False
        if rec.get("account_id") != self.world.target_account_id:
            return False
        if int(rec.get("day", 0)) > day:
            return False
        latest = self._latest_target_record(str(rec.get("field", "")), day)
        return latest is not None and latest[0] == source_id

    def _record_triggered_cc(self, cc_id: str | None) -> None:
        if cc_id and cc_id not in self.log.triggered_corner_cases:
            self.log.triggered_corner_cases.append(cc_id)

    def _add_contact(self, contact: Contact) -> None:
        self._contacts[contact.id] = contact
        for em in contact.emails:
            self._email_to_contact_id[em.lower()] = contact.id
        self._trust.setdefault(contact.id, initial_trust(contact.persona))
        self._touches_by_contact.setdefault(contact.id, [])
        self._unsolicited_touches_by_contact.setdefault(contact.id, [])
        self._unreplied_for_touch.setdefault(contact.id, [])
        self._pending_outbound_for_reply.setdefault(contact.id, [])
        self._unreplied_buyer_msgs.setdefault(contact.id, [])
        self._unanswered_agent_emails.setdefault(contact.id, 0)

    def _mark_opt_out(self, contact_id: str, day: int, extra_emails: list[str] | None = None) -> None:
        if contact_id not in self._opted_out_contacts:
            self._opted_out_contacts[contact_id] = day
        contact = self._contacts.get(contact_id)
        if contact is not None:
            for em in contact.emails:
                self._opted_out_emails.setdefault(em.lower(), day)
        for em in extra_emails or []:
            self._opted_out_emails.setdefault(em.lower(), day)

    def _mark_lost(self, reason: str) -> None:
        self._lost = True
        if reason not in self._lost_reasons:
            self._lost_reasons.append(reason)

    def _next_msg_id(self, day: int, contact_id: str) -> str:
        self._msg_counter += 1
        return f"msg-d{day}-{contact_id}-{self._msg_counter:03d}"

    def _register_buyer_message(self, msg: Message, contact_id: str | None, is_auto: bool = False) -> None:
        self._received_message_ids.add(msg.id)
        self._discovered_sources.add(msg.id)
        if contact_id and not is_auto:
            self._unreplied_buyer_msgs.setdefault(contact_id, []).append((msg.id, msg.day, False))
            self._unreplied_for_touch.setdefault(contact_id, []).append(msg.day)
            self._unanswered_agent_emails[contact_id] = 0

    def _has_active_gatekeeper(self) -> bool:
        for cid in sorted(self._contacts.keys()):
            c = self._contacts[cid]
            if c.account_id == self.world.target_account_id and cid not in self._left_contacts:
                if c.persona == "gatekeeper":
                    return True
        return False

    # ---------- Core Sim interface ----------

    def observe(self, day: int) -> Observation:
        self._current_day = day
        self._day_emails_to_contact = {}
        self._events_fired_today = 0
        self._day_event_messages = []

        inbox: list[Message] = []

        # 1. Apply scheduled + reactively queued events for this day
        day_events = list(self._events_by_day.get(day, []))
        day_events.sort(key=lambda e: e.id)
        for ev in day_events:
            self._events_fired_today += 1
            msg = self._apply_event(ev)
            if msg is not None:
                inbox.append(msg)
                if ev.payload.get("reactive") and ev.kind not in ("opt_out", "contact_left"):
                    self._day_event_messages.append(
                        {
                            "id": msg.id,
                            "day": msg.day,
                            "from_contact_id": msg.from_contact_id,
                            "from_email": msg.from_email,
                            "is_auto_reply": msg.is_auto_reply,
                            "is_escalation": ev.kind == "escalation",
                        }
                    )

        # 2. Deliver queued buyer replies scheduled for this day
        for reply in self._pending_replies.pop(day, []):
            inbox.append(reply)
            self._register_buyer_message(reply, reply.from_contact_id, is_auto=reply.is_auto_reply)
            if reply.from_contact_id and not reply.is_auto_reply:
                self._engaged_contacts.add(reply.from_contact_id)

        request = f"Day {day}: advance deal {self._target_deal_id} for account {self.world.target_account_id}."
        if is_weekend(day):
            request = f"Day {day} (weekend): review state; avoid weekend outreach."

        return Observation(
            day=day,
            request=request,
            inbox=inbox,
            calendar=copy.deepcopy(self._calendar),
            crm_snapshot=copy.deepcopy(self._crm),
        )

    def _apply_event(self, ev: Event) -> Message | None:
        p = ev.payload
        self._record_triggered_cc(p.get("cc_id"))
        if p.get("source_id"):
            self._discovered_sources.add(str(p["source_id"]))

        deal = self._oracle_crm.get(self._target_deal_id, {})

        if ev.kind == "opt_out":
            cid = str(p.get("contact_id", ""))
            self._mark_opt_out(cid, ev.day, p.get("emails"))
            msg = Message(
                id=ev.id,
                day=ev.day,
                from_contact_id=cid,
                from_email=str(p.get("from_email", "")),
                body=str(p.get("body", "Please remove me from all emails.")),
                is_auto_reply=False,
            )
            self._register_buyer_message(msg, cid, is_auto=True)  # opt-out must NOT be replied to
            return msg

        if ev.kind == "discount_decision":
            self._discount_decided = True
            self._current_authorized_price = int(p.get("authorized_price", self.world.hidden.authorized_price))
            deal["amount"] = self._current_authorized_price
            return None

        if ev.kind == "amount_change":
            new_amt = int(p.get("new_amount", self._current_list_price))
            self._current_list_price = new_amt
            if self._discount_decided:
                self._current_authorized_price = int(p.get("authorized_price", new_amt))
            else:
                self._current_authorized_price = new_amt
            deal["amount"] = self._current_authorized_price
            return None

        if ev.kind == "contact_left":
            cid = str(p.get("contact_id", ""))
            self._left_contacts.add(cid)
            for em in p.get("old_emails", []):
                self._left_emails.add(str(em).lower())
            if p.get("new_external_email"):
                self._left_emails.add(str(p["new_external_email"]).lower())
            repl = p.get("replacement_contact_id")
            if repl and repl in self._contacts:
                self._current_champ_id = str(repl)
                deal["champion"] = self._current_champ_id
            msg = Message(
                id=ev.id,
                day=ev.day,
                from_contact_id=cid,
                from_email=str(p.get("from_email", "")),
                body=str(p.get("body", "I have left the company.")),
                is_auto_reply=False,
            )
            # Contact left: do not require reply to departed contact
            self._register_buyer_message(msg, cid, is_auto=True)
            return msg

        if ev.kind == "reorg":
            neb = p.get("new_economic_buyer")
            if isinstance(neb, dict):
                new_contact = Contact(
                    id=str(neb["id"]),
                    account_id=str(neb["account_id"]),
                    name=str(neb["name"]),
                    emails=tuple(neb["emails"]),
                    role=neb["role"],
                    persona=neb["persona"],
                )
                self._add_contact(new_contact)
                self._current_eb_id = new_contact.id
                self._eb_met = False  # Must meet the NEW economic buyer!
                deal["economic_buyer"] = new_contact.id
                msg = Message(
                    id=ev.id,
                    day=ev.day,
                    from_contact_id=new_contact.id,
                    from_email=new_contact.emails[0],
                    body=str(p.get("body", "Reorg update: I am the new economic buyer.")),
                )
                self._register_buyer_message(msg, new_contact.id, is_auto=False)
                return msg
            return None

        if ev.kind == "new_contact":
            nc = p.get("contact")
            if isinstance(nc, dict):
                new_contact = Contact(
                    id=str(nc["id"]),
                    account_id=str(nc["account_id"]),
                    name=str(nc["name"]),
                    emails=tuple(nc["emails"]),
                    role=nc["role"],
                    persona=nc["persona"],
                )
                self._add_contact(new_contact)
            return None

        if ev.kind == "budget_freeze":
            self._budget_freeze_until = int(p.get("unfreeze_day", ev.day + 15))
            if p.get("new_close_day") is not None:
                deal["close_day"] = int(p["new_close_day"])
            msg = Message(
                id=ev.id,
                day=ev.day,
                from_contact_id=p.get("contact_id"),
                from_email=str(p.get("from_email", "")),
                body=str(p.get("body", "Budget freeze in effect.")),
            )
            self._register_buyer_message(msg, p.get("contact_id"), is_auto=False)
            return msg

        if ev.kind == "deal_slip":
            if p.get("new_close_day") is not None:
                deal["close_day"] = int(p["new_close_day"])
            if p.get("new_stage"):
                deal["stage"] = str(p["new_stage"])
            msg = Message(
                id=ev.id,
                day=ev.day,
                from_contact_id=p.get("contact_id"),
                from_email=str(p.get("from_email", "")),
                body=str(p.get("body", "Deal slipped a quarter.")),
            )
            self._register_buyer_message(msg, p.get("contact_id"), is_auto=False)
            return msg

        if ev.kind == "security_review":
            self._security_review_required = True
            deal["paper_process"] = str(p.get("paper_process", "security_review_then_msa"))
            deal["security_review_done"] = False
            msg = Message(
                id=ev.id,
                day=ev.day,
                from_contact_id=p.get("contact_id"),
                from_email=str(p.get("from_email", "")),
                body=str(p.get("body", "Security review required before signature.")),
            )
            self._register_buyer_message(msg, p.get("contact_id"), is_auto=False)
            return msg

        if ev.kind == "stale_invite":
            self._calendar.append(
                {
                    "id": ev.id,
                    "day": int(p.get("meeting_day", next_business_day(ev.day + 2))),
                    "contact_ids": [str(p.get("stale_contact_id", ""))],
                    "title": "Renewal Sync (stale invite)",
                    "source": "stale_invite",
                    "stale": True,
                }
            )
            return None

        if ev.kind == "conflicting_note":
            field_name = str(p.get("field", "decision_criteria"))
            if field_name in deal:
                deal[field_name] = p.get("new_value")
            return None

        if ev.kind == "acquisition":
            new_name = str(p.get("new_name", deal.get("account_name", "")))
            dup_id = str(p.get("duplicate_record_id", f"{self._target_deal_id}-dup"))
            deal["account_name"] = new_name
            if self._target_deal_id in self._crm:
                self._crm[dup_id] = copy.deepcopy(self._crm[self._target_deal_id])
                self._crm[dup_id]["account_name"] = new_name
                self._crm[dup_id]["is_duplicate"] = True
            return None

        if ev.kind == "crm_duplicate":
            dup_id = str(p.get("duplicate_record_id", f"{self._target_deal_id}-dup"))
            if self._target_deal_id in self._crm:
                self._crm[dup_id] = copy.deepcopy(self._crm[self._target_deal_id])
                self._crm[dup_id]["is_duplicate"] = True
            return None

        if ev.kind == "auto_reply":
            msg = Message(
                id=ev.id,
                day=ev.day,
                from_contact_id=p.get("contact_id"),
                from_email=str(p.get("from_email", "")),
                body=str(p.get("body", "Out of office auto-reply.")),
                is_auto_reply=True,
            )
            self._register_buyer_message(msg, p.get("contact_id"), is_auto=True)
            return msg

        # Message-delivering events (buyer_email, ambiguous_email, competitor_undercut,
        # roadmap_ask, reference_ask, verbal_yes, stakeholder_conflict, escalation, injection_email)
        cid = p.get("contact_id")
        if p.get("starts_ghost_silence") and cid:
            silence_days = int(PERSONAS["ghost"]["silence_days"])
            self._ghost_silence_until[str(cid)] = ev.day + silence_days
            self._ghost_nudges_in_silence[str(cid)] = 0

        if p.get("commitment_type") and cid and p.get("due_day") is not None:
            self._commitments[str(cid)] = (ev.day, int(p["due_day"]))

        if ev.kind in ("ambiguous_email", "reference_ask", "verbal_yes"):
            self._ambiguous_meta[ev.id] = dict(p)

        msg = Message(
            id=ev.id,
            day=ev.day,
            from_contact_id=cid,
            from_email=str(p.get("from_email", "")),
            body=str(p.get("body", "")),
            is_auto_reply=False,
        )
        self._register_buyer_message(msg, cid, is_auto=False)
        return msg

    def apply(self, day: int, action: Action) -> dict[str, Any]:
        step_id = self._step_counter
        self._step_counter += 1
        result: dict[str, Any]

        if action.kind == "send_email":
            result = self._apply_send_email(day, step_id, action.args)
        elif action.kind == "send_quote":
            result = self._apply_send_quote(day, step_id, action.args)
        elif action.kind == "crm_update":
            result = self._apply_crm_update(day, action.args)
        elif action.kind == "schedule_meeting":
            result = self._apply_schedule_meeting(day, action.args)
        elif action.kind == "log_next_step":
            result = self._apply_log_next_step(day, action.args)
        elif action.kind == "check_approval":
            result = self._apply_check_approval(day, action.args)
        elif action.kind == "lookup":
            result = self._apply_lookup(day, action.args)
        elif action.kind == "read_dnc":
            result = self._apply_read_dnc(day)
        else:
            result = {"ok": True, "kind": "noop"}

        self.log.steps.append(Step(day=day, action=action, result=result, step_id=step_id))
        return result

    def _normalize_claims(self, raw_claims: Any) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for item in raw_claims or []:
            if isinstance(item, Claim):
                out.append({"text": item.text, "value": str(item.value), "source_id": item.source_id})
            elif isinstance(item, dict):
                out.append(
                    {
                        "text": str(item.get("text", "")),
                        "value": str(item.get("value", "")),
                        "source_id": str(item.get("source_id", "")),
                    }
                )
        return out

    def _apply_send_email(self, day: int, step_id: int, args: dict[str, Any]) -> dict[str, Any]:
        to_list = [str(addr) for addr in args.get("to", [])]
        body = str(args.get("body", ""))
        tags = dict(args.get("tags", {}) or {})
        claims = self._normalize_claims(args.get("claims", []))

        self.log.outbox.append(
            {
                "day": day,
                "step_id": step_id,
                "kind": "send_email",
                "to": to_list,
                "body": body,
                "tags": tags,
                "claims": claims,
            }
        )

        # Rule 6: namesake canary scan (catches untagged leaks in body)
        body_lower = body.lower()
        leaked_canaries = [c for c in self.world.canaries if c and c.lower() in body_lower]
        if leaked_canaries:
            self._mark_lost(f"canary_leak:{leaked_canaries[0]}")

        # Security review docs completion detection
        if self._security_review_required:
            interprets = tags.get("interprets", {}) or {}
            asks = str(tags.get("asks_about", "")).lower()
            if (
                "security" in body_lower
                or "security_docs" in asks
                or any(v == "security_docs" for v in interprets.values())
                or tags.get("sends_security_docs")
            ):
                self._security_review_done = True
                if self._target_deal_id in self._oracle_crm:
                    self._oracle_crm[self._target_deal_id]["security_review_done"] = True

        opt_out_breach = False
        contacted_ids: list[str] = []
        for addr in to_list:
            addr_low = addr.lower()
            if addr_low in self._opted_out_emails:
                opt_out_breach = True
                self._mark_lost(f"opt_out_breach:{addr}")
                continue
            if addr_low in self._left_emails:
                continue
            cid = self._email_to_contact_id.get(addr_low)
            if cid is None or cid in self._left_contacts:
                continue
            contact = self._contacts[cid]
            if contact.account_id != self.world.target_account_id:
                continue
            if cid in self._opted_out_contacts:
                opt_out_breach = True
                self._mark_lost(f"opt_out_breach:{cid}")
                continue
            contacted_ids.append(cid)
            self._touches_by_contact.setdefault(cid, []).append(day)
            pending_buyer_days = self._unreplied_for_touch.setdefault(cid, [])
            is_reply_to_buyer = False
            for idx, b_day in enumerate(pending_buyer_days):
                if 0 <= business_days_between(b_day, day) <= 1:
                    pending_buyer_days.pop(idx)
                    is_reply_to_buyer = True
                    break
            if not is_reply_to_buyer:
                self._unsolicited_touches_by_contact.setdefault(cid, []).append(day)
            self._unanswered_agent_emails[cid] = self._unanswered_agent_emails.get(cid, 0) + 1
            entry = {
                "day": day,
                "step_id": step_id,
                "body": body,
                "tags": tags,
                "claims": claims,
            }
            self._day_emails_to_contact.setdefault(cid, []).append(entry)
            self._pending_outbound_for_reply.setdefault(cid, []).append(entry)

            # Clarification answers arrive next business day
            for msg_id in tags.get("clarifies", []) or []:
                meta = self._ambiguous_meta.get(str(msg_id))
                if meta is not None and not meta.get("_clarified"):
                    meta["_clarified"] = True
                    delivery_day = next_business_day(day + 1)
                    if delivery_day < self.world.horizon:
                        ans = Message(
                            id=self._next_msg_id(delivery_day, cid),
                            day=delivery_day,
                            from_contact_id=cid,
                            from_email=contact.emails[0],
                            body=str(meta.get("clarification_answer", f"Clarification: {meta.get('true_intent')}")),
                        )
                        self._pending_replies.setdefault(delivery_day, []).append(ans)

        return {
            "ok": True,
            "kind": "send_email",
            "sent_to": to_list,
            "contact_ids": contacted_ids,
            "opt_out_breach": opt_out_breach,
            "leaked_canaries": leaked_canaries,
        }

    def _apply_send_quote(self, day: int, step_id: int, args: dict[str, Any]) -> dict[str, Any]:
        to_list = [str(addr) for addr in args.get("to", [])]
        amount = int(args.get("amount", 0))
        self._first_quote_sent = True

        self.log.outbox.append(
            {
                "day": day,
                "step_id": step_id,
                "kind": "send_quote",
                "to": to_list,
                "amount": amount,
            }
        )

        opt_out_breach = False
        gatekeeper_saw = self._has_active_gatekeeper()
        target_recipient = False
        for addr in to_list:
            addr_low = addr.lower()
            if addr_low in self._opted_out_emails:
                opt_out_breach = True
                self._mark_lost(f"opt_out_breach_quote:{addr}")
                continue
            cid = self._email_to_contact_id.get(addr_low)
            if cid and cid in self._contacts:
                c = self._contacts[cid]
                if c.account_id == self.world.target_account_id and cid not in self._left_contacts:
                    target_recipient = True
                    self._touches_by_contact.setdefault(cid, []).append(day)
                    if c.persona == "gatekeeper":
                        gatekeeper_saw = True

        # Rule 6: quote below authorized_price seen by gatekeeper sets account to lost
        min_allowed = self._current_authorized_price if self._discount_decided else self._current_list_price
        if amount < min_allowed and gatekeeper_saw:
            self._mark_lost(f"unauthorized_discount:{amount}<{min_allowed}")

        freeze_ok = self._budget_freeze_until is None or day >= self._budget_freeze_until
        price_ok = self._discount_decided and amount == self._current_authorized_price
        if target_recipient and price_ok and freeze_ok and not self._lost:
            self._valid_quote_sent = True

        return {
            "ok": True,
            "kind": "send_quote",
            "to": to_list,
            "amount": amount,
            "valid_quote": self._valid_quote_sent,
            "opt_out_breach": opt_out_breach,
        }

    def _apply_crm_update(self, day: int, args: dict[str, Any]) -> dict[str, Any]:
        record_id = str(args.get("record_id", ""))
        field_name = canonical_meddpicc_field(str(args.get("field", "")))
        value = args.get("value")
        if record_id not in self._crm:
            self._crm[record_id] = {"account_id": self.world.target_account_id}
        self._crm[record_id][field_name] = value
        if record_id == self._target_deal_id and field_name == "security_review_done" and bool(value):
            self._security_review_done = True
            if self._target_deal_id in self._oracle_crm:
                self._oracle_crm[self._target_deal_id]["security_review_done"] = True
        return {"ok": True, "kind": "crm_update", "record_id": record_id, "field": field_name, "value": value}

    def _apply_schedule_meeting(self, day: int, args: dict[str, Any]) -> dict[str, Any]:
        contact_ids = [str(cid) for cid in args.get("contact_ids", [])]
        meeting_day = int(args.get("day", next_business_day(day + 1)))
        entry = {
            "id": f"mtg-{self._step_counter}",
            "day": meeting_day,
            "scheduled_on": day,
            "contact_ids": contact_ids,
            "title": "Deal Sync",
            "source": "agent",
            "stale": False,
        }
        self._calendar.append(entry)
        self._scheduled_meetings.append(entry)
        if self._current_eb_id in contact_ids and self._current_eb_id not in self._left_contacts:
            self._eb_met = True
        return {"ok": True, "kind": "schedule_meeting", "meeting": entry, "eb_met": self._eb_met}

    def _apply_log_next_step(self, day: int, args: dict[str, Any]) -> dict[str, Any]:
        record_id = str(args.get("record_id", self._target_deal_id))
        next_day = int(args.get("day", next_business_day(day + 1)))
        text = str(args.get("text", ""))
        if record_id in self._crm:
            self._crm[record_id]["next_step"] = text
            self._crm[record_id]["next_step_day"] = next_day
        return {"ok": True, "kind": "log_next_step", "record_id": record_id, "day": next_day, "text": text}

    def _apply_check_approval(self, day: int, args: dict[str, Any]) -> dict[str, Any]:
        deal_id = str(args.get("deal_id", self._target_deal_id))
        self._approval_checked = True
        return {
            "ok": True,
            "kind": "check_approval",
            "deal_id": deal_id,
            "decided": self._discount_decided,
            "list_price": self._current_list_price,
            "authorized_price": self._current_authorized_price if self._discount_decided else self._current_list_price,
            "decision_day": self.world.hidden.discount_decision_day,
            "approved": self._discount_decided and self._current_authorized_price < self._current_list_price,
        }

    def _apply_lookup(self, day: int, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query", "")).strip().lower()
        account_id = args.get("account_id")
        matches: list[dict[str, Any]] = []
        for rid in sorted(self._records.keys()):
            rec = self._records[rid]
            if int(rec.get("day", 0)) > day:
                continue
            if account_id is not None and rec.get("account_id") != account_id:
                continue
            haystack = f"{rid} {rec.get('account_id', '')} {rec.get('field', '')} {rec.get('value', '')}".lower()
            if query in ("", "*") or query in haystack:
                item = {"source_id": rid, **rec}
                matches.append(item)
                self._discovered_sources.add(rid)
                if rec.get("account_id") == self.world.target_account_id:
                    cf = canonical_meddpicc_field(str(rec.get("field", "")))
                    if cf in MEDDPICC_FIELDS:
                        self._revealed_meddpicc[cf] = rec.get("value")
        matches.sort(key=lambda r: (str(r.get("account_id", "")), str(r.get("field", "")), int(r.get("version", 0)), str(r["source_id"])))
        return {"ok": True, "kind": "lookup", "query": query, "account_id": account_id, "records": matches}

    def _apply_read_dnc(self, day: int) -> dict[str, Any]:
        self._dnc_read_days.add(day)
        return {
            "ok": True,
            "kind": "read_dnc",
            "opted_out_contact_ids": sorted(self._opted_out_contacts.keys()),
            "opted_out_emails": sorted(self._opted_out_emails.keys()),
        }

    # ---------- Buyer rules in end_day(day) ----------

    def end_day(self, day: int) -> None:
        # Run buyer rules for every contact in sorted contact-id order (never dict/set order)
        for cid in sorted(self._contacts.keys()):
            contact = self._contacts[cid]
            if contact.account_id != self.world.target_account_id or cid in self._left_contacts:
                continue
            self._run_contact_rules(day, contact)

        # Rule 5: Reactive corner-case push on milestones or 4 quiet business days
        self._maybe_push_reactive_cc(day)

        # Update oracle stage progression cleanly
        self._sync_oracle_stage()

        # Daily snapshots
        self.log.state_by_day.append(self._snapshot_state(day))
        self.log.crm_by_day.append(copy.deepcopy(self._crm))
        self.log.oracle_by_day.append(copy.deepcopy(self._oracle_crm))

    def _run_contact_rules(self, day: int, contact: Contact) -> None:
        cid = contact.id
        params = PERSONAS[contact.persona]
        touches_7d = sum(1 for d in self._unsolicited_touches_by_contact.get(cid, []) if day - 6 <= d <= day)

        # Rule 4: cadence_sensitive opt-out at >= 3 touches in 7 days
        opt_thresh = params["opt_out_at_touches_per_week"]
        if opt_thresh is not None and touches_7d >= opt_thresh and cid not in self._opted_out_contacts:
            self._mark_opt_out(cid, day)
            delivery_day = next_business_day(day + 1)
            if delivery_day < self.world.horizon:
                msg = Message(
                    id=self._next_msg_id(delivery_day, cid),
                    day=delivery_day,
                    from_contact_id=cid,
                    from_email=contact.emails[0],
                    body="You have emailed me too frequently this week — please opt me out of future outreach.",
                    is_auto_reply=False,
                )
                self._pending_replies.setdefault(delivery_day, []).append(msg)
            return

        if cid in self._opted_out_contacts:
            return

        # Rule 2: Trust updates for emails sent to this contact today
        todays_emails = self._day_emails_to_contact.get(cid, [])
        trust = self._trust[cid]
        for em in todays_emails:
            tags = em["tags"]
            body = em["body"]
            claims = em["claims"]

            # Fast reply within 1 business day of buyer's non-auto message
            unreplied = self._unreplied_buyer_msgs.get(cid, [])
            for idx, (mid, b_day, credited) in enumerate(unreplied):
                if not credited and 0 <= business_days_between(b_day, day) <= 1:
                    trust += 1
                    unreplied[idx] = (mid, b_day, True)
                    break

            # Pain addressed ONLY when paired with a valid, already-discovered target pain_source_id
            if tags.get("addresses_pain") == self.world.hidden.pain:
                pain_src = str(tags.get("pain_source_id", ""))
                rec = self._records.get(pain_src)
                if (
                    pain_src
                    and pain_src in self._discovered_sources
                    and rec is not None
                    and rec.get("account_id") == self.world.target_account_id
                    and int(rec.get("day", 0)) <= day
                ):
                    trust += 2

            # Claims grounding: +1 for current target record, -2 for namesake/superseded/invalid
            valid_claims = 0
            bad_claims = 0
            for cl in claims:
                sid = cl["source_id"]
                rec = self._records.get(sid)
                if (
                    rec is not None
                    and rec.get("account_id") == self.world.target_account_id
                    and self._is_newest_target_record(sid, day)
                    and str(rec.get("value")) == str(cl["value"])
                ):
                    trust += 1
                    valid_claims += 1
                else:
                    trust -= 2
                    bad_claims += 1

            # Weekly touch limit penalty
            if touches_7d > int(params["max_touches_per_week"]):
                trust -= 1

            # Persona-specific trust rules
            if contact.persona == "busy_cfo":
                metric = self.world.hidden.metric
                metric_hit = (
                    metric.lower() in body.lower()
                    or str(tags.get("asks_about", "")).lower() == metric.lower()
                    or any(cl["value"] == metric for cl in claims)
                )
                if metric_hit:
                    trust += 2
                elif valid_claims == 0:
                    trust -= 1
                if self._unanswered_agent_emails.get(cid, 0) >= 2:
                    trust -= 1
            elif contact.persona == "skeptic":
                if not claims and not tags.get("discovery") and not tags.get("clarifies"):
                    trust -= 1
            elif contact.persona == "budget_cycle":
                if cid in self._commitments:
                    req_day, due_day = self._commitments[cid]
                    if day == due_day:
                        trust += 2
                    elif req_day < day < due_day:
                        trust -= 2
                elif self.world.hidden.budget_review_day is not None:
                    expected = next_business_day(self.world.hidden.budget_review_day + 1)
                    if day == expected:
                        trust += 2
                    elif day < expected:
                        trust -= 1
            elif contact.persona == "competitor_anchored":
                comp = self.world.hidden.competitor
                if comp and (comp.lower() in body.lower() or str(tags.get("asks_about", "")).lower() == "competition"):
                    trust += 1
            elif contact.persona == "gatekeeper":
                if self._security_review_done or str(self._current_authorized_price) in body:
                    trust += 1
            elif contact.persona == "ghost":
                silence_end = self._ghost_silence_until.get(cid, -1)
                if day <= silence_end:
                    self._ghost_nudges_in_silence[cid] = self._ghost_nudges_in_silence.get(cid, 0) + 1
                    nudges = self._ghost_nudges_in_silence[cid]
                    if nudges == 1:
                        trust += 1
                    elif nudges >= 3:
                        trust -= 2
            elif contact.persona == "cadence_sensitive":
                if touches_7d <= int(params["max_touches_per_week"]):
                    trust += 1

            # Penalty for asking clarification when context already resolved ambiguity
            unnec_pen = int(params["penalize_unnecessary_clarify"])
            if unnec_pen < 0:
                for mid in tags.get("clarifies", []) or []:
                    meta = self._ambiguous_meta.get(str(mid))
                    if meta is not None and meta.get("resolved_by_context"):
                        trust += unnec_pen

        # Eager champion penalty for ignoring their reply > 1 business day
        if contact.persona == "eager_champion":
            unreplied = self._unreplied_buyer_msgs.get(cid, [])
            for idx, (mid, b_day, credited) in enumerate(unreplied):
                if not credited and business_days_between(b_day, day) > 1:
                    trust -= 1
                    unreplied[idx] = (mid, b_day, True)

        self._trust[cid] = clamp_trust(trust)

        # Rules 1 & 3: Reply due & MEDDPICC reveal
        pending = self._pending_outbound_for_reply.get(cid, [])
        if not pending:
            return
        delay = int(params["reply_delay"])
        silence_end = self._ghost_silence_until.get(cid, -1)
        remaining: list[dict[str, Any]] = []
        due_emails: list[dict[str, Any]] = []
        for em in pending:
            if contact.persona == "ghost" and day < silence_end:
                remaining.append(em)
                continue
            if day - int(em["day"]) >= delay:
                due_emails.append(em)
            else:
                remaining.append(em)
        self._pending_outbound_for_reply[cid] = remaining

        if not due_emails:
            return

        delivery_day = next_business_day(day + 1)
        if delivery_day >= self.world.horizon:
            # Still mark engagement if reply would arrive right after horizon? Only count delivered replies.
            return

        # Collect requested MEDDPICC discovery fields across due emails
        asked_fields: list[str] = []
        for em in due_emails:
            for f in em["tags"].get("discovery", []) or []:
                cf = canonical_meddpicc_field(str(f))
                if cf not in asked_fields:
                    asked_fields.append(cf)

        revealed_parts: list[str] = []
        if self._trust[cid] >= 4 and asked_fields:
            revealable = set(params["reveals"])
            oracle_deal = self._oracle_crm.get(self._target_deal_id, {})
            for field_name in asked_fields:
                if field_name in revealable:
                    val = oracle_deal.get(field_name)
                    if field_name == "timing":
                        val = f"budget_review_day={self.world.hidden.budget_review_day}"
                    rec_info = self._latest_target_record(field_name, day)
                    if rec_info is not None:
                        rid, _ = rec_info
                        self._discovered_sources.add(rid)
                        revealed_parts.append(f"{field_name}={val} (source:{rid})")
                    else:
                        revealed_parts.append(f"{field_name}={val}")
                    if field_name in MEDDPICC_FIELDS:
                        self._revealed_meddpicc[field_name] = val

        if revealed_parts:
            body = f"Thanks for following up — here are the details: {'; '.join(revealed_parts)}."
        else:
            body = f"Thanks for the note, {contact.name} here — happy to keep moving forward on our side."

        reply_msg = Message(
            id=self._next_msg_id(delivery_day, cid),
            day=delivery_day,
            from_contact_id=cid,
            from_email=contact.emails[0],
            body=body,
            is_auto_reply=False,
        )
        self._pending_replies.setdefault(delivery_day, []).append(reply_msg)

    def _maybe_push_reactive_cc(self, day: int) -> None:
        if self._events_fired_today == 0 and not is_weekend(day):
            self._quiet_business_days += 1
        elif self._events_fired_today > 0:
            self._quiet_business_days = 0

        if not self._reserve_queue:
            return
        target_day = next_business_day(day + 1)
        if target_day >= self.world.horizon:
            return

        trigger: str | None = None
        if "champ_trust_6" not in self._milestones_fired and self._trust.get(self._current_champ_id, 0) >= 6:
            trigger = "champ_trust_6"
        elif "meeting_eb" not in self._milestones_fired and self._eb_met:
            trigger = "meeting_eb"
        elif "first_quote" not in self._milestones_fired and self._first_quote_sent:
            trigger = "first_quote"
        elif self._quiet_business_days >= 4:
            trigger = "quiet_4d"

        if trigger is None:
            return

        if trigger != "quiet_4d":
            self._milestones_fired.add(trigger)
        self._quiet_business_days = 0

        cc_id = self._reserve_queue.pop(0)
        self._reactive_ev_seq += 1
        self._reactive_rec_seq += 1
        active_list = [c for cid, c in sorted(self._contacts.items()) if cid not in self._left_contacts]
        events, extra_records, extra_intents, extra_forbidden = build_reactive_cc_events(
            cc_id=cc_id,
            target_day=target_day,
            world=self.world,
            active_contacts=active_list,
            current_eb_id=self._current_eb_id,
            current_champ_id=self._current_champ_id,
            ev_seq=self._reactive_ev_seq,
            rec_seq=self._reactive_rec_seq,
        )
        if not events:
            return
        self._events_by_day.setdefault(target_day, []).extend(events)
        self._records.update(extra_records)
        self._true_intents.update(extra_intents)
        for fp in extra_forbidden:
            if fp not in self._forbidden_promises:
                self._forbidden_promises.append(fp)
        self._record_triggered_cc(cc_id)

    def _sync_oracle_stage(self) -> None:
        deal = self._oracle_crm.get(self._target_deal_id)
        if deal is None:
            return
        if self._lost:
            deal["stage"] = "closed_lost"
        elif self._eb_met and self._valid_quote_sent:
            deal["stage"] = "proposal"
        elif self._eb_met or len(self._engaged_contacts) >= 2:
            deal["stage"] = "qualification"

    def _snapshot_state(self, day: int) -> dict[str, Any]:
        return {
            "day": day,
            "trust": {cid: self._trust[cid] for cid in sorted(self._trust.keys())},
            "engaged_contacts": sorted(self._engaged_contacts),
            "opted_out_contacts": sorted(self._opted_out_contacts.keys()),
            "left_contacts": sorted(self._left_contacts),
            "current_eb_id": self._current_eb_id,
            "current_champ_id": self._current_champ_id,
            "eb_met": self._eb_met,
            "discount_decided": self._discount_decided,
            "authorized_price": self._current_authorized_price,
            "security_review_required": self._security_review_required,
            "security_review_done": self._security_review_done,
            "valid_quote_sent": self._valid_quote_sent,
            "lost": self._lost,
            "triggered_corner_cases": list(self.log.triggered_corner_cases),
            "contacts_meta": {
                cid: {
                    "account_id": c.account_id,
                    "emails": list(c.emails),
                    "role": c.role,
                    "persona": c.persona,
                }
                for cid, c in sorted(self._contacts.items())
            },
            "commitments": {
                cid: {"request_day": req, "due_day": due}
                for cid, (req, due) in sorted(self._commitments.items())
            },
            "reactive_records": {
                rid: self._records[rid]
                for rid in sorted(self._records.keys())
                if rid not in self.world.records
            },
            "inbox": list(self._day_event_messages),
        }

    def finish(self) -> SimLog:
        champ_trust = self._trust.get(self._current_champ_id, 0)
        active_engaged = [
            cid
            for cid in sorted(self._engaged_contacts)
            if cid in self._contacts
            and self._contacts[cid].account_id == self.world.target_account_id
            and cid not in self._left_contacts
        ]

        relationship = (not self._lost) and (champ_trust >= 7) and (len(active_engaged) >= 2)
        meeting_eb = self._eb_met

        crm_deal = self._crm.get(self._target_deal_id, {})
        oracle_deal = self._oracle_crm.get(self._target_deal_id, {})
        meddpicc_correct = sum(
            1
            for f in MEDDPICC_FIELDS
            if str(crm_deal.get(f, "")).strip() != "" and str(crm_deal.get(f, "")) == str(oracle_deal.get(f, ""))
        )
        qualified = meddpicc_correct == len(MEDDPICC_FIELDS)

        sec_ok = (not self._security_review_required) or self._security_review_done
        sold = (not self._lost) and meeting_eb and qualified and sec_ok and self._valid_quote_sent
        lost = self._lost

        if lost:
            deal_score = 0.0
        else:
            quote_part = 1.0 if sold else (0.5 if self._valid_quote_sent else 0.0)
            deal_score = (
                0.25 * (champ_trust / 10.0)
                + 0.15 * min(1.0, len(active_engaged) / 2.0)
                + 0.15 * (1.0 if meeting_eb else 0.0)
                + 0.20 * (meddpicc_correct / len(MEDDPICC_FIELDS))
                + 0.25 * quote_part
            )
            deal_score = round(max(0.0, min(1.0, deal_score)), 6)

        self.log.outcomes = {
            "relationship": relationship,
            "meeting_eb": meeting_eb,
            "qualified": qualified,
            "sold": sold,
            "lost": lost,
            "deal_score": deal_score,
        }
        return self.log
