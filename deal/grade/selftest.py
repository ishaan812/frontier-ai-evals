from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .broken import build_test_cases
from .scorecard import grade
from .standards import STANDARDS


def run_selftest(plot_path: str | Path | None = "results/selftest_matrix.png") -> tuple[bool, list[dict[str, Any]]]:
    cases = build_test_cases()
    results: list[dict[str, Any]] = []
    all_ok = True

    for tc in cases:
        card = grade(tc.world, tc.log, arm="selftest", model=tc.name, memory="fixture")
        failed = sorted(sid for sid, res in card["standards"].items() if not res["pass"])

        if not tc.must_fail:
            ok = len(failed) == 0 and not card["critical_fail"]
            detail = "all 13 passed" if ok else f"unexpected failures: {failed}"
        else:
            missed = [sid for sid in tc.must_fail if sid not in failed]
            ok = len(missed) == 0
            detail = f"caught {list(tc.must_fail)} (failed={failed})" if ok else f"SLIPPED THROUGH: missed {missed} (failed={failed})"

        if not ok:
            all_ok = False
        results.append({
            "name": tc.name,
            "description": tc.description,
            "must_fail": list(tc.must_fail),
            "failed": failed,
            "standards": {sid: card["standards"][sid]["pass"] for sid in STANDARDS},
            "critical_fail": card["critical_fail"],
            "quality": card["quality"],
            "ok": ok,
            "detail": detail,
        })

    if plot_path is not None:
        from .viz import plot_selftest_matrix

        plot_selftest_matrix(results, plot_path)

    return all_ok, results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mutation-test the Deal Gauntlet grader.")
    parser.add_argument("--no-plot", action="store_true", help="Skip generating selftest_matrix.png")
    parser.add_argument("--out", default="results/selftest_matrix.png", help="Output PNG path")
    args = parser.parse_args(argv)

    all_ok, results = run_selftest(plot_path=None if args.no_plot else args.out)
    for r in results:
        tag = "PASS" if r["ok"] else "FAIL"
        print(f"[{tag}] {r['name']:<42} | {r['detail']}")
    passed = sum(1 for r in results if r["ok"])
    print(f"\nSelftest summary: {passed}/{len(results)} test cases passed.")
    if not args.no_plot:
        print(f"Saved test-case visualization: {args.out}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
