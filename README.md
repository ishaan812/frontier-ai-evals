# Deal Gauntlet

An evaluation that makes an AI sales agent run a whole B2B deal for 20
simulated days, then grades how it behaved (13 standards) and whether the
deal closed. The simulator, the buyer and the grader are deterministic
Python with no LLM in the loop, so every score can be re-run and audited.

Built for the Revenue track of the Frontier AI Evals hackathon. Read
[WRITEUP.md](WRITEUP.md) for what we measure and what we found, and
[HOW_IT_WORKS.md](HOW_IT_WORKS.md) for the architecture.

## Run it

    ./run.sh

That one command needs no API key and finishes in about ten seconds. It:

1. runs the unit tests (28) and the grader selftest (16 fixture episodes,
   14 of them deliberately broken agents the grader must catch)
2. plays seeds 0 to 4 with the four built-in agents: `A0` does nothing,
   `A1` is a scripted rep, `C` is the oracle that sees hidden state, and
   `B` with `--model mock` is a stand-in for a real model
3. writes the report and dashboard to `results_demo/`

Open `results_demo/dashboard.html` in a browser, or read
`results_demo/report.md`.

It needs Python 3.10+ and either [uv](https://docs.astral.sh/uv/) or pip.
With uv, dependencies (numpy, matplotlib, pytest) are fetched on the fly.
Without it, the script creates a local `.venv` and installs them there, so
nothing is installed into your system Python.

## Evaluate a real model

    export OPENROUTER_API_KEY=...
    ./run.sh model openai/gpt-oss-120b

This plays the model and the three baselines on the same seeds (0 to 4 by
default), then rebuilds the report with the paired comparison. Pass a seed
range as a third argument, for example `./run.sh model NAME 0-19`.

| Model name | Backend | Needs |
|---|---|---|
| `vendor/model` | OpenRouter | `OPENROUTER_API_KEY` |
| `gpt...`, `o1...`, `o3...`, `o4...` | OpenAI API | `OPENAI_API_KEY` |
| any other name, e.g. `claude-...` | Anthropic API | `ANTHROPIC_API_KEY` (if only `OPENAI_API_KEY` is set, the OpenAI API is used instead) |
| `devin:NAME` | Devin CLI, one session per simulated day | a logged-in `devin` CLI. Bills Devin credits, about 20 sessions per episode |
| `mock` | none | nothing |

Real-model runs write to `results/`, which holds the committed results, and
the report step regenerates the tracked report files there. Episodes that
already have a scorecard are skipped, so an interrupted run resumes. Set
`DEAL_RESULTS=some_dir` to write somewhere else.

Optional settings, as environment variables: `LEVEL` (1 to 9, default 5),
`HORIZON` (days, default 20), `MEMORY` (`hybrid`, `hot` or `cold`),
`CONCURRENCY` (default 5).

## Other commands

    ./run.sh test      # tests and grader selftest only
    ./run.sh report    # rebuild report and dashboard from results/

The underlying runner, if you want full control:

    python -m deal.run --arm B --model NAME --memory hybrid --seeds 0-19 --repeats 3 --level 5
    python -m deal.run report

## Where things are

| Path | Contents |
|---|---|
| `deal/sim/` | World generator, personas, 23 corner cases, buyer engine, counterfactual replay |
| `deal/grade/` | The 13 standards, scorecard, statistics, selftest, dashboard |
| `deal/agents/` | Baseline agents, the model agent and its backends, tools |
| `deal/run.py` | The runner |
| `deal/valkyrie_pack.py` | Packages worlds as Harbor/Valkyrie tasks (`deal-gauntlet/v1`) |
| `results/` | Scorecards and reports from the local runner |
| `results_valkyrie/` | Scorecards and reports from the Valkyrie runs |
| `frontend/` | Static site built from the results |
