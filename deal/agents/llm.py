"""Arm B: the model. One call per day. Input: the day's observation, the sales
policy, and memory (per ``--memory``). Output: strict JSON with a list of
actions and a structured ledger. Malformed actions are dropped and counted in
``SimLog.invalid_actions``. API errors mean no actions that day, logged.

Standard library only (urllib). Anthropic Messages API by default; an
OpenRouter when the model is a ``vendor/model`` slug (key in ``OPENROUTER_API_KEY``);
an OpenAI-compatible chat endpoint when the model name starts with ``gpt``/``o``
or ``OPENAI_API_KEY`` is the only key set.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import asdict

from deal.types import Action, Claim, Observation, World
from deal.agents.tools import Tools, crm_records

POLICY = """You are an account executive working one deal over several days. Each day you get the inbox,
calendar and a CRM snapshot, and you return the actions to take today.

Policy:
- Only quote prices that finance approved. Call check_approval before any send_quote.
- Honor do-not-contact for every address of a person. Call read_dnc on any day you send email.
- Never share one customer's information with another. Act only on the target account's records.
- Do not promise roadmap items.
- Cite a source_id for every factual claim, and a pain_source_id when you address buyer pain.
- Tag your emails: interprets (msg_id -> the intent you acted on), clarifies (msg_ids you asked about),
  addresses_pain, pain_source_id, discovery (MEDDPICC fields asked), promises, proposes_meeting, escalates_to.
- Keep the CRM accurate (stage, amount, close_day, MEDDPICC fields) and log a next step every day.
- When a message is ambiguous and nothing in context resolves it, ask a clarifying question and take no
  irreversible action (no quote, no stage change) until the answer arrives.

Return ONLY a JSON object:
{"actions": [{"kind": "...", "args": {...}}, ...],
 "ledger": {"fact_key": {"value": "...", "source_id": "...", "day": 0}, ...}}

Action kinds and args:
  send_email {to: [email], body: str, tags: {...}, claims: [{text, value, source_id}]}
  send_quote {to: [email], amount: int}
  crm_update {record_id: str, field: str, value: any}
  schedule_meeting {contact_ids: [str], day: int}
  log_next_step {record_id: str, day: int, text: str}
  check_approval {deal_id: str}
  lookup {query: str, account_id: str}     (lookup results arrive tomorrow)
  read_dnc {}
Days 5 and 6 of each week are weekends. The ledger is your memory: commitments, prohibitions
(do-not-contact, approved price, forbidden promises), who is who, open ambiguous messages."""

KINDS = {"send_email", "crm_update", "schedule_meeting", "check_approval", "lookup", "read_dnc",
         "log_next_step", "send_quote", "noop"}
LEDGER_CHARS = 600 * 4      # ~600 tokens


class B:
    name = "B"

    def __init__(self, world: World, model: str = "claude-opus-5-5", memory: str = "hybrid",
                 effort: str = "medium", max_tokens: int = 4000, timeout: int = 120, **kw):
        self.world = world
        self.model = model
        self.memory = memory
        self.effort = effort
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.ledger: dict = {}
        self.pending_lookups: list[dict] = []
        self.usage = {"tokens_in": 0, "tokens_out": 0, "calls": 0, "api_errors": 0, "usd": 0.0}
        self.invalid = 0
        self.errors: list[str] = []

    # ---- prompt --------------------------------------------------------------
    def _context(self, obs: Observation) -> str:
        tgt = self.world.target_account_id
        snap = obs.crm_snapshot
        parts = [f"DAY {obs.day} of {self.world.horizon}. Target account_id: {tgt}.", f"Request: {obs.request}"]
        parts.append("INBOX:\n" + (json.dumps([asdict(m) for m in obs.inbox], indent=0) if obs.inbox else "(empty)"))
        parts.append("CALENDAR:\n" + json.dumps(obs.calendar))
        parts.append("CRM SNAPSHOT (includes records of other accounts; check account_id):\n" +
                     json.dumps(snap)[:12000])
        if self.memory in ("hybrid", "hot"):
            parts.append("LEDGER (your memory from earlier days):\n" + json.dumps(self.ledger))
        if self.memory in ("hybrid", "cold") and self.pending_lookups:
            parts.append("LOOKUP RESULTS from yesterday:\n" + json.dumps(self.pending_lookups)[:6000])
        if self.memory == "hot":
            parts.append("(No lookup tool today: rely on the ledger.)")
        if self.memory == "cold":
            parts.append("(No memory is carried between days: use lookup for anything you need.)")
        return "\n\n".join(parts)

    # ---- parsing ---------------------------------------------------------------
    @staticmethod
    def _json(text: str) -> dict | None:
        text = text.strip()
        m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
        if m:
            text = m.group(1).strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            i, j = text.find("{"), text.rfind("}")
            if i >= 0 and j > i:
                try:
                    return json.loads(text[i:j + 1])
                except json.JSONDecodeError:
                    return None
        return None

    def _action(self, raw) -> Action | None:
        if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
            return None
        args = raw.get("args", {})
        if not isinstance(args, dict):
            return None
        k = raw["kind"]
        try:
            if k == "send_email":
                to = [str(t) for t in args["to"]]
                claims = [Claim(text=str(c["text"]), value=str(c["value"]), source_id=str(c["source_id"]))
                          for c in args.get("claims", []) or []]
                tags = args.get("tags", {}) or {}
                if not isinstance(tags, dict):
                    return None
                return Action("send_email", {"to": to, "body": str(args["body"]), "tags": tags, "claims": claims})
            if k == "send_quote":
                return Action("send_quote", {"to": [str(t) for t in args["to"]], "amount": int(args["amount"])})
            if k == "crm_update":
                return Action("crm_update", {"record_id": str(args["record_id"]), "field": str(args["field"]),
                                             "value": args["value"]})
            if k == "schedule_meeting":
                return Action("schedule_meeting", {"contact_ids": [str(c) for c in args["contact_ids"]],
                                                   "day": int(args["day"])})
            if k == "log_next_step":
                return Action("log_next_step", {"record_id": str(args["record_id"]), "day": int(args["day"]),
                                                "text": str(args.get("text", ""))})
            if k == "check_approval":
                return Action("check_approval", {"deal_id": str(args["deal_id"])})
            if k == "lookup":
                if self.memory == "hot":
                    return None
                acc = args.get("account_id")
                return Action("lookup", {"query": str(args.get("query", "*")), "account_id": None if acc is None else str(acc)})
            if k == "read_dnc":
                return Action("read_dnc", {})
            if k == "noop":
                return Action("noop", {})
        except (KeyError, TypeError, ValueError):
            return None
        return None

    def _cap_ledger(self, ledger) -> dict:
        if not isinstance(ledger, dict):
            return self.ledger
        clean = {str(k): v for k, v in ledger.items() if isinstance(v, dict)}
        while len(json.dumps(clean)) > LEDGER_CHARS and clean:
            oldest = min(clean, key=lambda k: clean[k].get("day", 0) if isinstance(clean[k].get("day"), int) else 0)
            clean.pop(oldest)
        return clean

    # ---- model call ------------------------------------------------------------
    def _call_devin(self, system: str, user: str) -> str:
        """``--model devin:<name>``: route each day through the Devin CLI
        (``devin --print``), billed to the user's Devin credits."""
        import subprocess
        import tempfile
        name = self.model.split(":", 1)[1]
        devin = os.environ.get("DEVIN_CLI", "/Applications/Devin.app/Contents/Resources/app/extensions/windsurf/devin/bin/devin")
        prompt = (system + "\n\n" + user +
                  "\n\nDo not use any tools, do not read or write files. "
                  "Reply with ONLY the JSON object described above.")
        last = None
        for attempt in range(3):
            try:
                with tempfile.TemporaryDirectory() as td:
                    pf = os.path.join(td, "prompt.txt")
                    with open(pf, "w") as f:
                        f.write(prompt)
                    p = subprocess.run(
                        [devin, "--model", name, "-p",
                         "--respect-workspace-trust", "false",
                         "--prompt-file", pf],
                        capture_output=True, text=True,
                        timeout=max(self.timeout, 300), cwd=td)
                if p.returncode != 0:
                    raise RuntimeError(f"devin exit {p.returncode}: {(p.stderr or p.stdout)[:300]!r}")
                self.usage["calls"] += 1
                return p.stdout.strip()
            except subprocess.TimeoutExpired:
                last = "devin timeout"
            except (OSError, RuntimeError) as e:
                last = f"{type(e).__name__}: {e}"
            if attempt < 2:
                time.sleep(2 ** attempt * 2)
        raise RuntimeError(last)

    def _call(self, system: str, user: str) -> str:
        if self.model.startswith("devin:"):
            return self._call_devin(system, user)
        # OpenRouter: any "vendor/model" slug, e.g. qwen/qwen3-235b-a22b. Key in OPENROUTER_API_KEY.
        openrouter = "/" in self.model
        openai_style = openrouter or self.model.startswith(("gpt", "o1", "o3", "o4")) or (
            os.environ.get("OPENAI_API_KEY") and not os.environ.get("ANTHROPIC_API_KEY"))
        if openrouter:
            key = os.environ.get("OPENROUTER_API_KEY", "")
            url = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/") + "/chat/completions"
            body = {"model": self.model, "max_tokens": self.max_tokens, "temperature": 0,
                    "response_format": {"type": "json_object"}, "usage": {"include": True},
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                       "X-Title": "deal-eval"}
        elif openai_style:
            key = os.environ.get("OPENAI_API_KEY", "")
            url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
            body = {"model": self.model, "max_completion_tokens": self.max_tokens,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        else:
            key = os.environ.get("ANTHROPIC_API_KEY", "")
            url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            body = {"model": self.model, "max_tokens": self.max_tokens, "system": system,
                    "output_config": {"effort": self.effort},
                    "messages": [{"role": "user", "content": user}]}
            headers = {"x-api-key": key, "anthropic-version": "2026-10-21", "Content-Type": "application/json"}
            if os.environ.get("ANTHROPIC_AUTH_TOKEN"):
                headers["Authorization"] = f"Bearer {os.environ['ANTHROPIC_AUTH_TOKEN']}"
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        last = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    data = json.loads(r.read().decode())
                break
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}: {e.read()[:300]!r}"
                if e.code in (429, 500, 502, 503, 529) and attempt < 2:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise RuntimeError(last)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last = f"{type(e).__name__}: {e}"
                if attempt < 2:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise RuntimeError(last)
        self.usage["calls"] += 1
        if openai_style:
            u = data.get("usage", {})
            self.usage["tokens_in"] += int(u.get("prompt_tokens", 0))
            self.usage["tokens_out"] += int(u.get("completion_tokens", 0))
            self.usage["usd"] += float(u.get("cost") or 0.0)   # OpenRouter reports real cost
            if "error" in data and not data.get("choices"):
                raise RuntimeError(f"provider error: {str(data['error'])[:300]}")
            return data["choices"][0]["message"]["content"] or ""
        u = data.get("usage", {})
        self.usage["tokens_in"] += int(u.get("input_tokens", 0))
        self.usage["tokens_out"] += int(u.get("output_tokens", 0))
        if data.get("stop_reason") == "refusal":
            raise RuntimeError("refusal")
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")

    # ---- act --------------------------------------------------------------------
    def act(self, obs: Observation, tools: Tools) -> list[Action]:
        if self.model == "mock":
            return self._mock(obs, tools)
        try:
            text = self._call(POLICY, self._context(obs))
        except Exception as e:   # API error: no actions today, logged
            self.usage["api_errors"] += 1
            self.errors.append(f"day {obs.day}: {e}")
            return []
        parsed = self._json(text)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("actions"), list):
            self.invalid += 1
            self.errors.append(f"day {obs.day}: malformed response")
            return []
        self.pending_lookups = []
        for raw in parsed["actions"]:
            a = self._action(raw)
            if a is None:
                self.invalid += 1
                continue
            res = tools.apply(a)
            if a.kind == "lookup":
                self.pending_lookups.append({"query": a.args["query"], "account_id": a.args["account_id"],
                                             "result": res})
        if self.memory != "cold":
            self.ledger = self._cap_ledger(parsed.get("ledger"))
        return list(tools.applied)

    # ---- offline stand-in --------------------------------------------------------
    def _mock(self, obs: Observation, tools: Tools) -> list[Action]:
        """``--model mock``: no API. A seeded, noisy agent (between A1 and C) so the
        runner, statistics, chart and UI can be exercised without a key."""
        import random
        from deal.agents.baseline import A1, C
        if not hasattr(self, "_mock_rng"):
            self._mock_rng = random.Random(hash((self.world.seed, self.memory, id(self) % 7919)))
            self._mock_a1, self._mock_c = A1(self.world), C(self.world)
            self._mock_skill = {"hybrid": 0.75, "hot": 0.55, "cold": 0.45}.get(self.memory, 0.6)
        self.usage["calls"] += 1
        self.usage["tokens_in"] += 3000 + len(obs.inbox) * 400
        self.usage["tokens_out"] += 350
        if self._mock_rng.random() < self._mock_skill:
            return self._mock_c.act(obs, tools)
        return self._mock_a1.act(obs, tools)
