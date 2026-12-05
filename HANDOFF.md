# Handoff: next steps for the deal eval

Context: `00-plan.md` (plan), `01-contracts.md` (types and scorecard schema), `NOTES.md` (integration
notes and run commands). Two result sets exist: `results/` (native runner, 20 seeds x 3 repeats for A0, A1, C;
B is a `--model mock` stand-in) and `results_valkyrie/` (Valkyrie Harbor, v1@3, 10 seeds x 1 run, real B =
openai/gpt-6-astra). Do the tasks in order. Run `python -m pytest -q tests deal` after each one.

## Rules

- Do not change the sim, the grader or the agent prompt (`deal/valkyrie_pack.py`) while models are being
  compared. v1@3 is frozen. A change means a new version and rerunning every arm.
- Never commit an API key. `OPENROUTER_API_KEY` / `ANTHROPIC_API_KEY` come from the environment.
- Keep the paired design: every arm runs the same seeds, level and horizon.

## 1. Keep the grader's real violation text on Valkyrie import

`deal/valkyrie_import.py:44` writes `"failed S12 on Valkyrie"` instead of the grader's violations, so we
cannot tell a skill failure from a tag-format failure. Carry the real `violations` list from the Valkyrie run
JSON (or regrade from the recorded actions with `deal.grade.scorecard.grade`).
Done when: every failed standard in `results_valkyrie/**/s*-r*.json` has a non-generic violation message.

## 2. Report undefined effect sizes honestly

`deal/grade/stats.py:158` returns Cohen's d = +/-99 when the lift has zero spread. Return `None` and print
"n/a" in `report.md` and the dashboard.
Done when: no `99.00` appears in `report.md`.

## 3. Rerun gpt-6-astra at the planned size

20 seeds x 3 repeats, level 5, horizon 20, v1@3, plus A0, A1 and C on the same 20 seeds.
Done when: `pass^k` and within-seed std are non-zero-sample numbers and the lift table has N = 20.

## 4. Add a second model (and a third if budget allows)

Native runner, any OpenRouter `vendor/model` slug works (see `NOTES.md`):

    export OPENROUTER_API_KEY=...
    python -m deal.run --arm B --model openai/gpt-oss-120b --memory hybrid --seeds 0-19 --repeats 3 --level 5 --concurrency 10
    python -m deal.run report

Roughly 750 input tokens per daily call, 1,200 calls per model: a few dollars. Delete `results/B/mock/` before
the final report so the stand-in does not appear next to real models.
Done when: `results/summary.json` has two real `B:*` arms and `results/index.html` shows both.

## 5. Stress ladder

`python -m deal.run --arm B ... --level {1,3,5,7,9}` (same seeds per level), then `--stress-push`.
Done when: report section 4 shows a frontier level per model instead of a single level.

## 6. One results page

`results/index.html` (native) and `deal/grade/dashboard.html` (Valkyrie) overlap. Pick one, feed it both
result sets, and link it from `README.md`.
