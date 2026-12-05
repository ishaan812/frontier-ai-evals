#!/usr/bin/env bash
# Deal Gauntlet, one command. See README.md.
#   ./run.sh                    tests + grader selftest + baseline eval + report (no API key, about a minute)
#   ./run.sh test               tests and grader selftest only
#   ./run.sh model NAME [SEEDS] evaluate a real model against the baselines on the same seeds
#   ./run.sh report             rebuild the report and dashboard from results/
set -euo pipefail
cd "$(dirname "$0")"

if command -v uv >/dev/null 2>&1; then
  py() { uv run -q --with numpy --with matplotlib --with pytest python "$@"; }
else
  command -v python3 >/dev/null 2>&1 || { echo "Need uv or python3 (3.10+) on PATH." >&2; exit 1; }
  if [ ! -x .venv/bin/python ]; then
    echo "== creating .venv and installing numpy, matplotlib, pytest"
    python3 -m venv .venv
    .venv/bin/python -m pip install -q numpy matplotlib pytest
  fi
  py() { .venv/bin/python "$@"; }
fi

check() {
  echo "== unit tests"
  py -m pytest -q tests deal
  echo "== grader selftest (16 fixture episodes)"
  py -m deal.grade.selftest --no-plot
}

evaluate() {  # evaluate SEEDS [MODEL]
  local seeds="$1" model="${2:-}"
  for arm in A0 A1 C; do
    echo "== arm $arm, seeds $seeds"
    py -m deal.run --arm "$arm" --seeds "$seeds" --level "${LEVEL:-5}" --horizon "${HORIZON:-20}"
  done
  if [ -n "$model" ]; then
    echo "== arm B ($model), seeds $seeds"
    py -m deal.run --arm B --model "$model" --memory "${MEMORY:-hybrid}" --seeds "$seeds" \
      --level "${LEVEL:-5}" --horizon "${HORIZON:-20}" --concurrency "${CONCURRENCY:-5}"
  fi
}

build_report() {
  local dir="${DEAL_RESULTS:-results}"
  echo "== report"
  py -m deal.run report
  py -m deal.grade.web --results "$dir" --export "$dir/dashboard.html"
  echo
  echo "Report:    $dir/report.md"
  echo "Dashboard: $dir/dashboard.html"
}

case "${1:-demo}" in
  demo)
    export DEAL_RESULTS="${DEAL_RESULTS:-results_demo}"
    check
    evaluate "${SEEDS:-0-4}" mock
    build_report
    ;;
  test) check ;;
  model)
    [ $# -ge 2 ] || { echo "usage: ./run.sh model NAME [SEEDS]" >&2; exit 2; }
    evaluate "${3:-0-4}" "$2"
    build_report
    ;;
  report) build_report ;;
  *) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
