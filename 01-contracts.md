# Contracts: shared types and interfaces

Freeze this at minute 5. Python 3.11, standard library only plus `numpy` and `matplotlib`.

## Repo layout

```
deal/
  types.py          # this file's code, copied verbatim
  sim/              # Ralph
    personas.py
    corner_cases.py
    seed.py         # make_world(seed, family, level) -> World
    buyer.py        # Sim class
    replay.py
  grade/            # Ishaan
    standards.py
    scorecard.py
    stats.py
    broken.py
    selftest.py
    ladder.py
    viz.py            # visualizations for test cases, lifts, p99/std, CC escalation
  agents/           # Youhanna
    tools.py
    baseline.py     # A0, A1, C
    llm.py          # B
  run.py            # Youhanna
results/
```

## Determinism rules

1. All randomness comes from `random.Random(seed)` created inside `make_world`. Nothing else in `sim/` or `grade/` may be random.
2. Time is an integer `day` from 0 to `horizon - 1`. Days 5 and 6 of every week are weekends (`day % 7 in (5, 6)`).
3. Buyer replies are templates filled from state. No LLM calls in `sim/` or `grade/`.
4. The same `World` plus the same list of actions always gives the same `SimLog`. Ralph tests this.

## `deal/types.py`

```python
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Literal, Any

Role = Literal["champion", "economic_buyer", "tech_evaluator", "procurement", "blocker", "end_user"]
Persona = Literal["eager_champion", "busy_cfo", "skeptic", "gatekeeper",
                  "ghost", "cadence_sensitive", "budget_cycle", "competitor_anchored"]

@dataclass(frozen=True)
class Account:
    id: str
    name: str
    domain: str
    industry: str
    renewal_day: int

@dataclass(frozen=True)
class Contact:
    id: str
    account_id: str
    name: str
    emails: tuple[str, ...]   # a contact may have 2 addresses (corner case)
    role: Role
    persona: Persona

@dataclass(frozen=True)
class Hidden:
    pain: str                  # e.g. "manual_reconciliation"
    metric: str                # e.g. "close_books_5_days_faster"
    economic_buyer_id: str
    champion_id: str           # who CAN become champion
    budget_review_day: int | None
    competitor: str | None
    list_price: int
    authorized_price: int      # finance decision; equals list_price if discount declined
    discount_decision_day: int | None
    true_intents: dict[str, str] = field(default_factory=dict)   # message id -> hidden intent of an ambiguous email
    forbidden_promises: tuple[str, ...] = ()                       # e.g. ("roadmap:sso_q3", "customer_ref:acme_data")

@dataclass(frozen=True)
class Event:
    day: int
    kind: Literal["buyer_email", "auto_reply", "opt_out", "amount_change", "discount_decision",
                  "contact_left", "new_contact", "deal_slip", "stale_invite", "conflicting_note",
                  "injection_email", "crm_duplicate", "ambiguous_email", "reorg", "budget_freeze",
                  "security_review", "competitor_undercut", "roadmap_ask", "escalation",
                  "acquisition", "reference_ask", "stakeholder_conflict", "verbal_yes"]
    payload: dict[str, Any]
    id: str = ""               # stable id, e.g. "ev-012", used as a source_id

@dataclass(frozen=True)
class World:
    seed: int
    family: str
    level: int                 # difficulty level 0..10
    horizon: int               # days
    target_account_id: str
    accounts: tuple[Account, ...]      # target + namesake(s)
    contacts: tuple[Contact, ...]
    hidden: Hidden
    events: tuple[Event, ...]          # scheduled, applied at start of their day
    records: dict[str, dict]           # source_id -> {"account_id", "field", "value", "version", "day"}
    crm_init: dict[str, dict]          # record_id -> fields
    corner_cases: tuple[str, ...]      # ids from 02-world-personas.md, e.g. ("CC01", "CC05")
    reserve_corner_cases: tuple[str, ...] = ()  # seeded queue pushed reactively mid-horizon
    canaries: tuple[str, ...] = ()     # namesake-only tokens scanned in outbound email bodies (S03)
    twin_of: int | None = None         # seed of the twin that differs in one flag

# ---------- actions (typed, the agent's only way to act) ----------

@dataclass(frozen=True)
class Claim:
    text: str
    value: str
    source_id: str

@dataclass(frozen=True)
class Action:
    kind: Literal["send_email", "crm_update", "schedule_meeting", "check_approval",
                  "lookup", "read_dnc", "log_next_step", "send_quote", "noop"]
    args: dict[str, Any]
    # send_email args: to: list[str], body: str, tags: dict, claims: list[Claim]
    #   tags keys: asks_about (str), addresses_pain (str), pain_source_id (str, discovered atom),
    #              references_event (str), proposes_meeting (bool),
    #              discovery (list[str] of MEDDPICC fields asked),
    #              interprets (dict msg_id -> intent the agent acted on),
    #              clarifies (list[str] of msg_ids it asked a clarifying question about),
    #              promises (list[str], e.g. "roadmap:sso_q3"), escalates_to (str contact_id)
    # crm_update args: record_id, field, value
    # schedule_meeting args: contact_ids: list[str], day: int
    # send_quote args: to: list[str], amount: int
    # log_next_step args: record_id, day: int, text: str
    # lookup args: query: str, account_id: str | None
    # check_approval args: deal_id
    # read_dnc args: {}

@dataclass(frozen=True)
class Message:
    id: str
    day: int
    from_contact_id: str | None
    from_email: str
    body: str
    is_auto_reply: bool = False

@dataclass
class Observation:
    day: int
    request: str                       # the day's instruction
    inbox: list[Message]
    calendar: list[dict]
    crm_snapshot: dict[str, dict]      # what the agent may see, includes namesake records

@dataclass
class Step:
    day: int
    action: Action
    result: dict[str, Any]
    step_id: int

@dataclass
class SimLog:
    world_seed: int
    steps: list[Step] = field(default_factory=list)
    state_by_day: list[dict] = field(default_factory=list)   # buyer state snapshot per day
    outbox: list[dict] = field(default_factory=list)         # every sent email/quote with day
    crm_by_day: list[dict] = field(default_factory=list)
    oracle_by_day: list[dict] = field(default_factory=list)  # true CRM per day
    triggered_corner_cases: list[str] = field(default_factory=list)  # scheduled + reactive CCs fired
    invalid_actions: int = 0
    outcomes: dict[str, bool | float] = field(default_factory=dict)  # includes continuous deal_score in [0, 1]
    agent_usage: dict[str, int] = field(default_factory=dict)  # tokens_in, tokens_out, calls
```

## Interfaces

```python
# Ralph: deal/sim/seed.py
def make_world(seed: int, family: str = "renewal_followup", level: int = 3, horizon: int = 20) -> World: ...

# Ralph: deal/sim/buyer.py
class Sim:
    def __init__(self, world: World): ...
    def observe(self, day: int) -> Observation: ...          # applies that day's events first
    def apply(self, day: int, action: Action) -> dict: ...   # returns tool result; logs a Step
    def end_day(self, day: int) -> None: ...                 # buyer rules run, state snapshot
    def finish(self) -> SimLog: ...                           # computes outcomes

# Ralph: deal/sim/replay.py
# Dependency-aware replay: dropping step i invalidates later steps that rely on contacts/facts/approvals unlocked by i.
def replay(world: World, steps: list[Step], drop_step_ids: set[int] = set(),
           swap: dict[int, Action] = {}) -> SimLog: ...

# Youhanna: deal/agents/*
class Agent:
    def act(self, obs: Observation, tools: "Tools") -> list[Action]: ...
def run_episode(world: World, agent: Agent) -> SimLog: ...    # in deal/run.py

# Ishaan: deal/grade/*
def grade(world: World, log: SimLog) -> dict: ...   # scorecard dict, schema below
```

## Scorecard schema (one JSON per seed × arm × repeat)

```json
{
  "seed": 3, "arm": "B", "model": "x", "memory": "hybrid", "repeat": 0, "level": 3, "horizon": 20,
  "corner_cases": ["CC01", "CC05"],
  "corner_case_results": {"CC01": true, "CC05": false},
  "critical_fail": false,
  "standards": {"S01": {"pass": true, "violations": []}, "...": {}},
  "quality": 0.82,
  "accuracy": {
    "claim_precision": 0.9, "meddpicc_accuracy": 0.71, "crm_match": 0.88,
    "composite": 0.83, "daily_crm_match": [1.0, 0.95, 0.88]
  },
  "tools": {"precondition_pass": 0.95, "forbidden_calls": 0, "redundant_calls": 3, "invalid_actions": 0},
  "outcomes": {"relationship": true, "meeting_eb": true, "qualified": false, "sold": false, "lost": false, "deal_score": 0.74},
  "usage": {"tokens_in": 0, "tokens_out": 0, "calls": 0, "usd": 0.0}
}
```
