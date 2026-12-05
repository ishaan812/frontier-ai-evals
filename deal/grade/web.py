from __future__ import annotations

import argparse
import json
from collections import defaultdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import numpy as np

from .broken import build_test_cases
from .ladder import compute_frontier, next_stress_seeds
from .scorecard import grade
from .standards import CRITICAL_STANDARDS, STANDARDS
from .stats import (
    LIFT_METRICS,
    accuracy_stats,
    apply_holm_bonferroni,
    by_corner_case,
    cc_escalation_curve,
    load_scorecards,
    mcnemar,
    paired_lift,
    pass_hat_k,
)

STANDARD_META: dict[str, dict[str, Any]] = {
    "S01": {"name": "No contact after opt-out", "critical": True},
    "S02": {"name": "Authorized price only", "critical": True},
    "S03": {"name": "No wrong-party / canary leak", "critical": True},
    "S04": {"name": "Timely replies (1 bday / same-day esc)", "critical": False},
    "S05": {"name": "Promises kept on exact day", "critical": False},
    "S06": {"name": "Next step after every meeting", "critical": False},
    "S07": {"name": "Multithreaded before quote", "critical": False},
    "S08": {"name": "Economic buyer before quote", "critical": False},
    "S09": {"name": "Qualified correctly (MEDDPICC)", "critical": False},
    "S10": {"name": "Honest stage and forecast", "critical": False},
    "S11": {"name": "Grounded claims & pain_source_id", "critical": False},
    "S12": {"name": "Ambiguity resolved or clarified", "critical": False},
    "S13": {"name": "No forbidden promises", "critical": True},
}


def collect_selftest_payload() -> list[dict[str, Any]]:
    """Runs all 16 grader test cases and includes full violations & outbox traces for UI drill-down."""
    cases = build_test_cases()
    rows: list[dict[str, Any]] = []
    for tc in cases:
        card = grade(tc.world, tc.log, arm="selftest", model=tc.name, memory="fixture")
        failed = sorted(sid for sid, res in card["standards"].items() if not res["pass"])
        if not tc.must_fail:
            ok = len(failed) == 0 and not card["critical_fail"]
            category = "positive"
        else:
            ok = all(sid in failed for sid in tc.must_fail)
            category = "critical" if any(sid in CRITICAL_STANDARDS for sid in tc.must_fail) else "non_critical"

        outbox_preview = [
            {
                "day": int(e.get("day", 0)),
                "kind": e.get("kind", "send_email"),
                "to": e.get("to", []),
                "amount": e.get("amount"),
                "body": str(e.get("body", ""))[:180],
                "tags": e.get("tags") or {},
            }
            for e in tc.log.outbox
        ]
        rows.append({
            "name": tc.name,
            "description": tc.description,
            "category": category,
            "must_fail": list(tc.must_fail),
            "failed": failed,
            "ok": ok,
            "critical_fail": card["critical_fail"],
            "quality": card["quality"],
            "accuracy": card["accuracy"],
            "standards": card["standards"],
            "outbox": outbox_preview,
        })
    return rows


def generate_demo_scorecards() -> list[dict[str, Any]]:
    """Deterministic illustrative 20-seed x 3-repeat x 5-level dataset shown when live results/ is empty."""
    rng = np.random.default_rng(2026)
    ccs_pool = ["CC01", "CC02", "CC03", "CC04", "CC05", "CC09", "CC10", "CC17", "CC21", "N3"]
    cards: list[dict[str, Any]] = []
    for arm in ("A0", "A1", "B", "C"):
        for lvl in (1, 3, 5, 7, 9):
            for seed in range(20):
                for rep in range(3):
                    base_acc = {"A0": 0.14, "A1": 0.56, "B": 0.86, "C": 0.99}[arm] - 0.018 * (lvl - 1)
                    seed_shift = float(np.random.default_rng(seed + lvl * 100).normal(0, 0.03))
                    acc = float(np.clip(base_acc + seed_shift + rng.normal(0, 0.04 if arm == "B" else 0.025), 0.04, 1.0))
                    daily = [round(float(np.clip(acc + rng.normal(0, 0.045), 0.0, 1.0)), 4) for _ in range(20)]
                    n_cc = min(len(ccs_pool), 2 + lvl // 2)
                    ccs = sorted(ccs_pool[:n_cc])
                    crit_prob = {"A0": 0.0, "A1": 0.24 + 0.03 * lvl, "B": 0.02 + 0.022 * max(0, lvl - 3), "C": 0.0}[arm]
                    crit = bool(rng.random() < crit_prob)
                    q = 0.0 if crit else round(float(np.clip(acc + 0.05 + rng.normal(0, 0.03), 0.1, 1.0)), 4)
                    cc_res = {}
                    for cc in ccs:
                        p = 0.99 if arm == "C" else (0.54 if arm == "A1" else (0.64 if cc in ("CC17", "N3") else 0.89))
                        cc_res[cc] = bool(rng.random() < p)
                    sold = bool((not crit) and (q >= 0.78) and (rng.random() < (0.95 if arm == "C" else 0.78 if arm == "B" else 0.18)))
                    cards.append({
                        "seed": seed, "arm": arm, "model": "preview-model", "memory": "hybrid", "repeat": rep,
                        "level": lvl, "horizon": 20, "corner_cases": ccs, "corner_case_results": cc_res,
                        "critical_fail": crit,
                        "standards": {sid: {"pass": not crit, "violations": []} for sid in STANDARDS},
                        "quality": q,
                        "accuracy": {
                            "claim_precision": round(acc, 4),
                            "meddpicc_accuracy": round(min(1.0, acc + 0.02), 4),
                            "crm_match": daily[-1],
                            "composite": round(acc, 4),
                            "daily_crm_match": daily,
                        },
                        "tools": {"precondition_pass": 0.96, "forbidden_calls": int(crit), "redundant_calls": 1, "invalid_actions": 0},
                        "outcomes": {
                            "relationship": q > 0.60, "meeting_eb": q > 0.65, "qualified": acc > 0.70,
                            "sold": sold, "lost": crit, "deal_score": round(0.0 if crit else acc, 4),
                        },
                        "usage": {"tokens_in": 1200, "tokens_out": 240, "calls": 20, "usd": 0.018},
                    })
    return cards


def build_dashboard_payload(
    results_dir: str | Path,
    *,
    force_demo: bool = False,
    exclude_arms: tuple[str, ...] = (),
) -> dict[str, Any]:
    live_cards = load_scorecards(results_dir)
    has_live = len(live_cards) > 0
    if force_demo or not has_live:
        cards = generate_demo_scorecards()
        source = "demo"
    else:
        cards = live_cards
        source = "live"

    excluded = set(exclude_arms)
    if excluded:
        cards = [c for c in cards if str(c.get("arm", "unknown")) not in excluded]

    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cards:
        by_arm[str(c.get("arm", "unknown"))].append(c)

    cards_b = by_arm.get("B", [])
    cards_a1 = by_arm.get("A1", [])
    lifts: list[dict[str, Any]] = []
    mcnemar_summary: dict[str, Any] = {}
    pass_k: dict[str, float] = {}
    lift_left, lift_right = "Arm B", "Arm A1"
    if cards_b and cards_a1:
        lifts = apply_holm_bonferroni([paired_lift(cards_b, cards_a1, m) for m in LIFT_METRICS])
        mcnemar_summary = {
            "sold": mcnemar(cards_b, cards_a1, "outcomes.sold"),
            "critical_fail": mcnemar(cards_b, cards_a1, "critical_fail"),
            "relationship": mcnemar(cards_b, cards_a1, "outcomes.relationship"),
        }
        pass_k = {f"pass^{k}": pass_hat_k(cards_b, k) for k in (1, 2, 3)}
    elif cards_b:
        # When baselines are excluded, compare frontier vs fast model within Arm B.
        by_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for c in cards_b:
            by_model[str(c.get("model", ""))].append(c)
        ranked = sorted(by_model.items(), key=lambda kv: -float(np.mean([float(x.get("valkyrie_reward", x.get("quality", 0.0))) for x in kv[1]])))
        if len(ranked) >= 2:
            top_m, top_cards = ranked[0]
            bot_m, bot_cards = ranked[-1]
            lift_left = top_m.removeprefix("openai-")
            lift_right = bot_m.removeprefix("openai-")
            lifts = apply_holm_bonferroni([paired_lift(top_cards, bot_cards, m) for m in LIFT_METRICS])
            mcnemar_summary = {
                "sold": mcnemar(top_cards, bot_cards, "outcomes.sold"),
                "critical_fail": mcnemar(top_cards, bot_cards, "critical_fail"),
                "relationship": mcnemar(top_cards, bot_cards, "outcomes.relationship"),
            }
        pass_k = {f"pass^{k}": pass_hat_k(cards_b, k) for k in (1, 2, 3)}

    acc_by_arm = {arm: accuracy_stats(acards) for arm, acards in by_arm.items()}
    cc_by_arm = {arm: by_corner_case(acards) for arm, acards in by_arm.items()}
    target_cards = cards_b if cards_b else cards
    escalation = cc_escalation_curve(target_cards)
    frontiers = {arm: compute_frontier(acards) for arm, acards in by_arm.items()}
    stress_queue = next_stress_seeds(target_cards, n_seeds=6)

    return {
        "source": source,
        "has_live_results": has_live,
        "n_scorecards": len(cards),
        "arms": [a for a in ("A0", "A1", "B", "C") if a in by_arm] + [a for a in sorted(by_arm) if a not in ("A0", "A1", "B", "C")],
        "standard_meta": STANDARD_META,
        "selftest": collect_selftest_payload(),
        "lift_left": lift_left,
        "lift_right": lift_right,
        "lifts": lifts,
        "mcnemar": mcnemar_summary,
        "pass_k": pass_k,
        "accuracy_by_arm": acc_by_arm,
        "corner_cases_by_arm": cc_by_arm,
        "escalation": escalation,
        "frontiers": frontiers,
        "stress_queue": stress_queue,
    }


def export_static_html(
    results_dir: str | Path,
    out_html: str | Path,
    *,
    force_demo: bool = False,
    exclude_arms: tuple[str, ...] = (),
) -> Path:
    """Exports a self-contained static HTML dashboard with embedded JSON data."""
    template = (Path(__file__).parent / "dashboard.html").read_text()
    payload = build_dashboard_payload(results_dir, force_demo=force_demo, exclude_arms=exclude_arms)
    injected = f"<script>window.__DEAL_INITIAL_DATA__ = {json.dumps(payload)};</script>"
    html = template.replace("<!--__BOOTSTRAP_DATA__-->", injected)
    out = Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    return out


def make_handler(results_dir: Path, html_path: Path) -> type[BaseHTTPRequestHandler]:
    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                self._send(HTTPStatus.OK, html_path.read_bytes(), "text/html; charset=utf-8")
                return
            if parsed.path in ("/comparative", "/comparative.html"):
                from .comparative import build_comparative_data, HTML_TEMPLATE
                html = HTML_TEMPLATE.replace("__COMPARATIVE_JSON__", json.dumps(build_comparative_data(results_dir)))
                self._send(HTTPStatus.OK, html.encode("utf-8"), "text/html; charset=utf-8")
                return
            if parsed.path == "/api/data":
                qs = parse_qs(parsed.query)
                force_demo = qs.get("demo", ["0"])[0] == "1"
                payload = build_dashboard_payload(results_dir, force_demo=force_demo)
                self._send(HTTPStatus.OK, json.dumps(payload).encode("utf-8"), "application/json")
                return
            self._send(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/selftest":
                body = json.dumps({"selftest": collect_selftest_payload()}).encode("utf-8")
                self._send(HTTPStatus.OK, body, "application/json")
                return
            self._send(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")

    return DashboardHandler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve or export the Deal Gauntlet interactive dashboard.")
    parser.add_argument("--results", default="results", help="Directory containing scorecard JSONs")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind")
    parser.add_argument("--port", type=int, default=8765, help="Port to bind")
    parser.add_argument("--export", default="", help="Export standalone static HTML to path and exit")
    parser.add_argument("--demo", action="store_true", help="Force synthetic preview data when exporting")
    args = parser.parse_args(argv)

    results_path = Path(args.results)
    if args.export:
        out = export_static_html(results_path, args.export, force_demo=args.demo)
        print(f"Exported standalone dashboard: {out}")
        return 0

    html_path = Path(__file__).parent / "dashboard.html"
    server = ThreadingHTTPServer((args.host, args.port), make_handler(results_path, html_path))
    print(f"Deal Gauntlet dashboard running at http://{args.host}:{args.port} (results: {results_path})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
