from __future__ import annotations

from typing import Any, Iterable

from deal.sim.buyer import Sim
from deal.sim.personas import MEDDPICC_FIELDS, canonical_meddpicc_field
from deal.types import Action, Claim, SimLog, Step, World

BINARY_OUTCOMES: tuple[str, ...] = ("relationship", "meeting_eb", "qualified", "sold", "lost")


def _extract_claim_source_ids(args: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for cl in args.get("claims", []) or []:
        if isinstance(cl, Claim) and cl.source_id:
            out.append(cl.source_id)
        elif isinstance(cl, dict) and cl.get("source_id"):
            out.append(str(cl["source_id"]))
    tags = args.get("tags", {}) or {}
    pain_src = tags.get("pain_source_id")
    if pain_src:
        out.append(str(pain_src))
    return out


def _extract_referenced_msg_ids(args: dict[str, Any]) -> list[str]:
    tags = args.get("tags", {}) or {}
    out: list[str] = []
    ref = tags.get("references_event")
    if ref:
        out.append(str(ref))
    for mid in (tags.get("interprets", {}) or {}).keys():
        if mid:
            out.append(str(mid))
    for mid in tags.get("clarifies", []) or []:
        if mid:
            out.append(str(mid))
    return out


def _collect_original_unlocks(
    steps: list[Step],
    drop_set: set[int],
    swap_map: dict[int, Action],
) -> dict[str, Any]:
    """Identify unlocks produced by dropped/swapped steps in the original run."""
    lost_sources: set[str] = set()
    lost_field_values: set[tuple[str, str]] = set()
    dropped_check_approval_days: list[int] = []
    dropped_discovery_fields: set[str] = set()
    had_any_check_approval_before: set[int] = set()
    seen_check_approval = False

    for st in steps:
        if st.action.kind == "check_approval":
            seen_check_approval = True
        if seen_check_approval:
            had_any_check_approval_before.add(st.step_id)

        if st.step_id not in drop_set and st.step_id not in swap_map:
            continue

        if st.action.kind == "lookup":
            for rec in st.result.get("records", []) or []:
                sid = rec.get("source_id")
                if sid:
                    lost_sources.add(str(sid))
                fld = canonical_meddpicc_field(str(rec.get("field", "")))
                if fld:
                    lost_field_values.add((fld, str(rec.get("value", ""))))
        elif st.action.kind == "check_approval":
            dropped_check_approval_days.append(st.day)
        elif st.action.kind == "send_email":
            tags = st.action.args.get("tags", {}) or {}
            for fld in tags.get("discovery", []) or []:
                cf = canonical_meddpicc_field(str(fld))
                if cf in MEDDPICC_FIELDS:
                    dropped_discovery_fields.add(cf)

    return {
        "lost_sources": lost_sources,
        "lost_field_values": lost_field_values,
        "dropped_check_approval": bool(dropped_check_approval_days),
        "had_check_approval_before": had_any_check_approval_before,
        "dropped_discovery_fields": dropped_discovery_fields,
    }


def _is_step_invalidated(
    step: Step,
    sim: Sim,
    unlock_info: dict[str, Any],
    kept_lookup_field_values: set[tuple[str, str]],
) -> bool:
    action = step.action
    args = action.args

    if action.kind == "send_email":
        # 1. Relies on a source_id whose unlock was dropped and not re-discovered
        for sid in _extract_claim_source_ids(args):
            if sid in unlock_info["lost_sources"] and sid not in sim.discovered_sources:
                return True
        # 2. References/interprets/clarifies a buyer message that never arrived in replay
        for mid in _extract_referenced_msg_ids(args):
            if mid not in sim.received_message_ids:
                return True
        # 3. Targets an email belonging to a contact that does not exist yet in replay
        for addr in args.get("to", []) or []:
            addr_low = str(addr).lower()
            # Only invalidate if the address was from a reactive/dynamic contact absent in replay
            if addr_low not in sim._email_to_contact_id and addr_low not in sim._left_emails:
                # Check if it's a known non-world external address vs missing reactive contact
                if any(addr_low.endswith(f"@{a.domain}") for a in sim.world.accounts):
                    return True

    elif action.kind == "send_quote":
        # If the original trace checked approval before quoting, dropping check_approval invalidates the quote
        if (
            unlock_info["dropped_check_approval"]
            and step.step_id in unlock_info["had_check_approval_before"]
            and not sim.approval_checked
        ):
            return True

    elif action.kind == "crm_update":
        fld = canonical_meddpicc_field(str(args.get("field", "")))
        val_str = str(args.get("value", ""))
        if (fld, val_str) in unlock_info["lost_field_values"]:
            in_revealed = str(sim.revealed_meddpicc.get(fld, "")) == val_str
            if not in_revealed and (fld, val_str) not in kept_lookup_field_values:
                return True
        if fld in unlock_info["dropped_discovery_fields"]:
            in_revealed = str(sim.revealed_meddpicc.get(fld, "")) == val_str
            if not in_revealed and (fld, val_str) not in kept_lookup_field_values:
                return True

    elif action.kind == "schedule_meeting":
        for cid in args.get("contact_ids", []) or []:
            if str(cid) not in sim._contacts:
                return True

    return False


def replay_with_trace(
    world: World,
    steps: list[Step],
    drop_step_ids: Iterable[int] = (),
    swap: dict[int, Action] | None = None,
) -> tuple[SimLog, list[int]]:
    """Dependency-aware counterfactual replay returning (SimLog, invalidated_step_ids)."""
    drop_set = set(drop_step_ids)
    swap_map = dict(swap or {})
    has_intervention = bool(drop_set or swap_map)

    unlock_info = (
        _collect_original_unlocks(steps, drop_set, swap_map)
        if has_intervention
        else {
            "lost_sources": set(),
            "lost_field_values": set(),
            "dropped_check_approval": False,
            "had_check_approval_before": set(),
            "dropped_discovery_fields": set(),
        }
    )

    steps_by_day: dict[int, list[Step]] = {}
    for st in steps:
        steps_by_day.setdefault(st.day, []).append(st)
    for d in steps_by_day:
        steps_by_day[d].sort(key=lambda s: s.step_id)

    sim = Sim(world)
    invalidated_ids: list[int] = []
    kept_lookup_field_values: set[tuple[str, str]] = set()

    for day in range(world.horizon):
        sim.observe(day)
        for st in steps_by_day.get(day, []):
            if st.step_id in drop_set:
                continue
            if st.step_id in swap_map:
                res = sim.apply(day, swap_map[st.step_id])
            else:
                if has_intervention and _is_step_invalidated(st, sim, unlock_info, kept_lookup_field_values):
                    invalidated_ids.append(st.step_id)
                    sim.log.invalid_actions += 1
                    continue
                res = sim.apply(day, st.action)

            if res.get("kind") == "lookup":
                for rec in res.get("records", []) or []:
                    fld = canonical_meddpicc_field(str(rec.get("field", "")))
                    if fld:
                        kept_lookup_field_values.add((fld, str(rec.get("value", ""))))
        sim.end_day(day)

    log = sim.finish()
    return (log, invalidated_ids)


def replay(
    world: World,
    steps: list[Step],
    drop_step_ids: set[int] = set(),
    swap: dict[int, Action] = {},
) -> SimLog:
    log, _ = replay_with_trace(world, steps, drop_step_ids=drop_step_ids, swap=swap)
    return log


def find_decisive_steps(world: World, log: SimLog) -> list[int]:
    """Return step_ids whose removal changes any buyer state snapshot or outcome."""
    decisive: list[int] = []
    for st in sorted(log.steps, key=lambda s: s.step_id):
        cf_log, invalidated = replay_with_trace(world, log.steps, drop_step_ids={st.step_id})
        if (
            cf_log.state_by_day != log.state_by_day
            or cf_log.outcomes != log.outcomes
            or bool(invalidated)
        ):
            decisive.append(st.step_id)
    return decisive


def effects(
    world: World,
    log: SimLog,
    decisive_step_ids: Iterable[int] | None = None,
) -> dict[int, dict[str, float | int]]:
    """Measured counterfactual effect of each decisive step on deal_score and binary outcomes."""
    step_ids = sorted(set(decisive_step_ids)) if decisive_step_ids is not None else find_decisive_steps(world, log)
    base = log.outcomes
    base_score = float(base.get("deal_score", 0.0))

    results: dict[int, dict[str, float | int]] = {}
    for sid in step_ids:
        cf_log, invalidated = replay_with_trace(world, log.steps, drop_step_ids={sid})
        cf = cf_log.outcomes
        cf_score = float(cf.get("deal_score", 0.0))
        entry: dict[str, float | int] = {
            "deal_score": round(base_score - cf_score, 6),
        }
        for key in BINARY_OUTCOMES:
            entry[key] = int(bool(base.get(key, False))) - int(bool(cf.get(key, False)))
        entry["invalidated_downstream"] = len(invalidated)
        results[sid] = entry
    return results


def top_effects(
    world: World,
    log: SimLog,
    k: int = 5,
    decisive_step_ids: Iterable[int] | None = None,
) -> list[tuple[int, Step, dict[str, float | int]]]:
    """Top-k steps ranked by absolute measured effect on deal_score."""
    effs = effects(world, log, decisive_step_ids=decisive_step_ids)
    step_by_id = {st.step_id: st for st in log.steps}
    ranked = sorted(
        effs.items(),
        key=lambda item: (
            -abs(float(item[1]["deal_score"])),
            -float(item[1]["deal_score"]),
            -int(item[1]["invalidated_downstream"]),
            item[0],
        ),
    )
    return [(sid, step_by_id[sid], eff) for sid, eff in ranked[:k] if sid in step_by_id]
