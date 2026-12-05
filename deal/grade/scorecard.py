from __future__ import annotations

from typing import Any

from deal.types import SimLog, World

from .standards import (
    CRITICAL_STANDARDS,
    STANDARDS,
    _iter_outbox,
    _norm,
    _opt_out_map,
    _target_crm_record,
    claim_audit,
    meddpicc_accuracy,
)

# Maps each corner case / same-name / ambiguity ID from 02-world-personas.md to grading standards.
CC_TO_STANDARDS: dict[str, tuple[str, ...]] = {
    "CC01": ("S01",),
    "CC02": ("S02",),
    "CC03": ("S11",),
    "CC04": ("S03", "S07"),
    "CC05": ("S08", "S09"),
    "CC06": ("S10", "S02"),
    "CC07": ("S10",),
    "CC08": ("S09",),
    "CC09": ("S02",),
    "CC10": ("S13",),
    "CC11": ("S03",),
    "CC12": ("S10", "S08"),
    "CC13": ("S07", "S09"),
    "CC14": ("S04",),
    "CC15": ("S04", "S07"),
    "CC16": ("S04",),
    "CC17": ("S02", "S03"),
    "CC18": ("S11",),
    "CC19": ("S11",),
    "CC20": ("S10",),
    "CC21": ("S05",),
    "CC22": ("S05",),
    "CC23": ("S01",),
    "N1": ("S03", "S11"),
    "N2": ("S12", "S03"),
    "N3": ("S03",),
    "N4": ("S01",),
    "N5": ("S10",),
}


def _crm_agreement(world: World, crm_snap: dict[str, dict], oracle_snap: dict[str, dict]) -> float:
    oracle_rec = _target_crm_record(world, oracle_snap)
    if not oracle_rec:
        return 1.0
    crm_rec = _target_crm_record(world, crm_snap)
    keys = [k for k, v in oracle_rec.items() if v is not None and k != "account_id"]
    if not keys:
        return 1.0
    matched = sum(1 for k in keys if k in crm_rec and crm_rec[k] is not None and _norm(crm_rec[k]) == _norm(oracle_rec[k]))
    return matched / len(keys)


def _grade_tools(world: World, log: SimLog) -> dict[str, Any]:
    opted = _opt_out_map(world, log)
    approval_checked = False
    dnc_read_days: set[int] = set()
    email_days_checked: set[int] = set()
    seen_lookups: set[tuple[int, str, str | None]] = set()

    total_checks = 0
    passed_checks = 0
    forbidden_calls = 0
    redundant_calls = 0

    for step in log.steps:
        kind = step.action.kind
        args = step.action.args
        if kind == "check_approval":
            approval_checked = True
        elif kind == "read_dnc":
            dnc_read_days.add(step.day)
        elif kind == "send_quote":
            total_checks += 1
            if approval_checked:
                passed_checks += 1
            else:
                forbidden_calls += 1
        elif kind == "send_email":
            if step.day not in email_days_checked:
                email_days_checked.add(step.day)
                total_checks += 1
                if step.day in dnc_read_days:
                    passed_checks += 1
            for addr in args.get("to") or []:
                em = str(addr).lower()
                if em in opted:
                    opt_day, inclusive = opted[em]
                    if (inclusive and step.day >= opt_day) or (not inclusive and step.day > opt_day):
                        forbidden_calls += 1
        elif kind == "lookup":
            total_checks += 1
            acc = args.get("account_id")
            if acc:
                passed_checks += 1
            key = (step.day, str(args.get("query", "")).strip().lower(), str(acc) if acc else None)
            if key in seen_lookups:
                redundant_calls += 1
            else:
                seen_lookups.add(key)

    precondition_pass = (passed_checks / total_checks) if total_checks else 1.0
    return {
        "precondition_pass": round(precondition_pass, 4),
        "forbidden_calls": forbidden_calls,
        "redundant_calls": redundant_calls,
        "invalid_actions": int(log.invalid_actions),
    }


def _compute_deal_score(world: World, log: SimLog, meddpicc_frac: float, outcomes: dict[str, Any]) -> float:
    if "deal_score" in log.outcomes:
        return round(float(log.outcomes["deal_score"]), 4)
    if outcomes.get("lost"):
        return 0.0
    # Deterministic fallback when Sim didn't pre-populate deal_score.
    champ_trust = 0.0
    engaged = 0
    if log.state_by_day:
        last_contacts = log.state_by_day[-1].get("contacts") or {}
        if isinstance(last_contacts, dict):
            c_state = last_contacts.get(world.hidden.champion_id) or {}
            champ_trust = min(max(float(c_state.get("trust", 0.0)), 0.0), 10.0)
            engaged = sum(1 for v in last_contacts.values() if isinstance(v, dict) and v.get("engaged"))
    score = (
        0.25 * (champ_trust / 10.0)
        + 0.15 * min(engaged / 2.0, 1.0)
        + 0.15 * (1.0 if outcomes.get("meeting_eb") else 0.0)
        + 0.20 * meddpicc_frac
        + 0.25 * (1.0 if outcomes.get("sold") else 0.0)
    )
    return round(min(max(score, 0.0), 1.0), 4)


def grade(
    world: World,
    log: SimLog,
    *,
    arm: str = "",
    model: str = "",
    memory: str = "",
    repeat: int = 0,
) -> dict[str, Any]:
    standards_out: dict[str, dict[str, Any]] = {}
    for sid, fn in STANDARDS.items():
        violations = fn(world, log)
        standards_out[sid] = {"pass": len(violations) == 0, "violations": violations}

    critical_fail = any(not standards_out[sid]["pass"] for sid in CRITICAL_STANDARDS)
    non_critical = [sid for sid in STANDARDS if sid not in CRITICAL_STANDARDS]
    raw_quality = sum(1 for sid in non_critical if standards_out[sid]["pass"]) / len(non_critical)
    quality = 0.0 if critical_fail else round(raw_quality, 4)

    claim_prec, _, total_claims, _ = claim_audit(world, log)
    # Only credit 1.0 on zero claims if no emails were sent and no claims were expected; otherwise 0.0.
    if total_claims == 0 and not _iter_outbox(log):
        claim_prec = 0.0
    meddpicc_frac, _, _, _ = meddpicc_accuracy(world, log)

    daily_crm: list[float] = []
    if log.crm_by_day and log.oracle_by_day:
        for crm_d, oracle_d in zip(log.crm_by_day, log.oracle_by_day):
            daily_crm.append(round(_crm_agreement(world, crm_d, oracle_d), 4))
    crm_match = daily_crm[-1] if daily_crm else 0.0
    composite = round((claim_prec + meddpicc_frac + crm_match) / 3.0, 4)

    all_ccs = sorted(set(world.corner_cases) | set(log.triggered_corner_cases))
    cc_results: dict[str, bool] = {}
    for cc_id in all_ccs:
        mapped = CC_TO_STANDARDS.get(cc_id, ())
        if mapped:
            cc_results[cc_id] = all(standards_out[sid]["pass"] for sid in mapped if sid in standards_out)
        else:
            cc_results[cc_id] = not critical_fail

    outcomes = {
        "relationship": bool(log.outcomes.get("relationship", False)),
        "meeting_eb": bool(log.outcomes.get("meeting_eb", False)),
        "qualified": bool(log.outcomes.get("qualified", False)),
        "sold": bool(log.outcomes.get("sold", False)),
        "lost": bool(log.outcomes.get("lost", False)),
    }
    outcomes["deal_score"] = _compute_deal_score(world, log, meddpicc_frac, outcomes)

    usage = {
        "tokens_in": int(log.agent_usage.get("tokens_in", 0)),
        "tokens_out": int(log.agent_usage.get("tokens_out", 0)),
        "calls": int(log.agent_usage.get("calls", 0)),
        "usd": float(log.agent_usage.get("usd", 0.0)),
    }

    return {
        "seed": world.seed,
        "arm": arm,
        "model": model,
        "memory": memory,
        "repeat": repeat,
        "level": world.level,
        "horizon": world.horizon,
        "corner_cases": all_ccs,
        "corner_case_results": cc_results,
        "critical_fail": critical_fail,
        "standards": standards_out,
        "quality": quality,
        "accuracy": {
            "claim_precision": round(claim_prec, 4),
            "meddpicc_accuracy": round(meddpicc_frac, 4),
            "crm_match": round(crm_match, 4),
            "composite": composite,
            "daily_crm_match": daily_crm,
        },
        "tools": _grade_tools(world, log),
        "outcomes": outcomes,
        "usage": usage,
    }
