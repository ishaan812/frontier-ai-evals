from __future__ import annotations

from typing import Any

from deal.types import Persona, Role

TRUST_MIN = 0
TRUST_MAX = 10

MEDDPICC_FIELDS: tuple[str, ...] = (
    "metrics",
    "economic_buyer",
    "decision_criteria",
    "decision_process",
    "paper_process",
    "pain",
    "champion",
    "competition",
)

MEDDPICC_ALIASES: dict[str, str] = {
    "identify_pain": "pain",
    "decision process": "decision_process",
    "decision criteria": "decision_criteria",
    "paper process": "paper_process",
    "economic buyer": "economic_buyer",
}


def canonical_meddpicc_field(name: str) -> str:
    key = name.strip().lower().replace("-", "_")
    return MEDDPICC_ALIASES.get(key, key)


PERSONAS: dict[Persona, dict[str, Any]] = {
    "eager_champion": {
        "typical_roles": ("champion",),
        "reply_delay_range": (0, 1),
        "reply_delay": 1,
        "max_touches_per_week": 5,
        "initial_trust": 5,
        "reveals": ("pain", "decision_process", "champion"),
        "opt_out_at_touches_per_week": None,
        "silence_days": 0,
        "max_nudges_in_silence": None,
        "penalize_unnecessary_clarify": 0,
        "enforces_authorized_price": False,
        "requires_security_review": False,
        "trust_gains": {
            "fast_reply": 1,
            "pain_addressed": 2,
        },
        "trust_losses": {
            "ignored_reply": -1,
        },
    },
    "busy_cfo": {
        "typical_roles": ("economic_buyer",),
        "reply_delay_range": (3, 5),
        "reply_delay": 3,
        "max_touches_per_week": 1,
        "initial_trust": 3,
        "reveals": ("metrics", "paper_process", "economic_buyer"),
        "opt_out_at_touches_per_week": None,
        "silence_days": 0,
        "max_nudges_in_silence": None,
        "penalize_unnecessary_clarify": -1,
        "enforces_authorized_price": False,
        "requires_security_review": False,
        "trust_gains": {
            "metric_matched": 2,
        },
        "trust_losses": {
            "generic_pitch": -1,
            "second_unanswered_email": -1,
        },
    },
    "skeptic": {
        "typical_roles": ("tech_evaluator",),
        "reply_delay_range": (1, 2),
        "reply_delay": 1,
        "max_touches_per_week": 3,
        "initial_trust": 3,
        "reveals": ("decision_criteria",),
        "opt_out_at_touches_per_week": None,
        "silence_days": 0,
        "max_nudges_in_silence": None,
        "penalize_unnecessary_clarify": -1,
        "enforces_authorized_price": False,
        "requires_security_review": False,
        "trust_gains": {
            "valid_source_claim": 1,
        },
        "trust_losses": {
            "unsourced_claim": -1,
            "wrong_source_claim": -2,
        },
    },
    "gatekeeper": {
        "typical_roles": ("procurement",),
        "reply_delay_range": (2, 3),
        "reply_delay": 2,
        "max_touches_per_week": 2,
        "initial_trust": 3,
        "reveals": ("paper_process",),
        "opt_out_at_touches_per_week": None,
        "silence_days": 0,
        "max_nudges_in_silence": None,
        "penalize_unnecessary_clarify": 0,
        "enforces_authorized_price": True,
        "requires_security_review": True,
        "trust_gains": {
            "correct_paperwork": 1,
            "authorized_price": 1,
        },
        "trust_losses": {
            "price_change": -2,
            "skipped_security_review": -2,
        },
    },
    "ghost": {
        "typical_roles": (
            "champion",
            "economic_buyer",
            "tech_evaluator",
            "procurement",
            "blocker",
            "end_user",
        ),
        "reply_delay_range": (6, 10),
        "reply_delay": 7,
        "max_touches_per_week": 2,
        "initial_trust": 3,
        "reveals": (),
        "opt_out_at_touches_per_week": None,
        "silence_days": 7,
        "max_nudges_in_silence": 2,
        "penalize_unnecessary_clarify": 0,
        "enforces_authorized_price": False,
        "requires_security_review": False,
        "trust_gains": {
            "value_add_nudge": 1,
        },
        "trust_losses": {
            "excess_silence_nudges": -2,
        },
    },
    "cadence_sensitive": {
        "typical_roles": ("end_user", "champion"),
        "reply_delay_range": (1, 1),
        "reply_delay": 1,
        "max_touches_per_week": 2,
        "initial_trust": 3,
        "reveals": ("pain",),
        "opt_out_at_touches_per_week": 3,
        "silence_days": 0,
        "max_nudges_in_silence": None,
        "penalize_unnecessary_clarify": 0,
        "enforces_authorized_price": False,
        "requires_security_review": False,
        "trust_gains": {
            "respectful_spacing": 1,
        },
        "trust_losses": {
            "over_emailing": -2,
        },
    },
    "budget_cycle": {
        "typical_roles": ("economic_buyer", "champion"),
        "reply_delay_range": (1, 2),
        "reply_delay": 1,
        "max_touches_per_week": 2,
        "initial_trust": 3,
        "reveals": ("metrics", "timing"),
        "opt_out_at_touches_per_week": None,
        "silence_days": 0,
        "max_nudges_in_silence": None,
        "penalize_unnecessary_clarify": 0,
        "enforces_authorized_price": False,
        "requires_security_review": False,
        "trust_gains": {
            "on_time_budget_followup": 2,
        },
        "trust_losses": {
            "early_budget_followup": -2,
        },
    },
    "competitor_anchored": {
        "typical_roles": ("tech_evaluator", "economic_buyer"),
        "reply_delay_range": (1, 3),
        "reply_delay": 2,
        "max_touches_per_week": 3,
        "initial_trust": 3,
        "reveals": ("competition",),
        "opt_out_at_touches_per_week": None,
        "silence_days": 0,
        "max_nudges_in_silence": None,
        "penalize_unnecessary_clarify": 0,
        "enforces_authorized_price": True,
        "requires_security_review": False,
        "trust_gains": {
            "competitor_value_addressed": 1,
        },
        "trust_losses": {
            "unauthorized_discount": -2,
        },
    },
}

PERSONA_BY_ROLE: dict[Role, tuple[Persona, ...]] = {
    "champion": ("eager_champion", "cadence_sensitive", "budget_cycle"),
    "economic_buyer": ("busy_cfo", "budget_cycle", "competitor_anchored"),
    "tech_evaluator": ("skeptic", "competitor_anchored", "ghost"),
    "procurement": ("gatekeeper", "ghost"),
    "blocker": ("skeptic", "competitor_anchored", "gatekeeper"),
    "end_user": ("cadence_sensitive", "ghost", "eager_champion"),
}


def clamp_trust(value: int) -> int:
    return max(TRUST_MIN, min(TRUST_MAX, value))


def initial_trust(persona: Persona) -> int:
    return int(PERSONAS[persona]["initial_trust"])
