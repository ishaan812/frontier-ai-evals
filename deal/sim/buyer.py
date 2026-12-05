from __future__ import annotations

import copy
from typing import Any

from deal.types import Action, Message, Observation, SimLog, Step, World


class Sim:
    def __init__(self, world: World):
        self.world = world
        self.log = SimLog(world_seed=world.seed)
        self._crm: dict[str, dict[str, Any]] = copy.deepcopy(world.crm_init)
        self._calendar: list[dict[str, Any]] = []
        self._step_counter = 0

    def observe(self, day: int) -> Observation:
        inbox: list[Message] = []
        for ev in self.world.events:
            if ev.day != day:
                continue
            if ev.kind == "buyer_email":
                inbox.append(
                    Message(
                        id=ev.id,
                        day=day,
                        from_contact_id=ev.payload.get("contact_id"),
                        from_email=ev.payload.get("from_email", ""),
                        body=ev.payload.get("body", ""),
                    )
                )
        return Observation(
            day=day,
            request=f"Day {day}: advance the deal for account {self.world.target_account_id}.",
            inbox=inbox,
            calendar=copy.deepcopy(self._calendar),
            crm_snapshot=copy.deepcopy(self._crm),
        )

    def apply(self, day: int, action: Action) -> dict[str, Any]:
        step_id = self._step_counter
        self._step_counter += 1
        result: dict[str, Any] = {"ok": True, "kind": action.kind}
        if action.kind in ("send_email", "send_quote"):
            self.log.outbox.append({"day": day, "step_id": step_id, "kind": action.kind, **action.args})
        self.log.steps.append(Step(day=day, action=action, result=result, step_id=step_id))
        return result

    def end_day(self, day: int) -> None:
        self.log.state_by_day.append({"day": day})
        self.log.crm_by_day.append(copy.deepcopy(self._crm))
        self.log.oracle_by_day.append(copy.deepcopy(self._crm))

    def finish(self) -> SimLog:
        self.log.outcomes = {}
        return self.log
