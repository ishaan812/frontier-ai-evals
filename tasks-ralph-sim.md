# Ralph: world seeding and buyer simulator

Folder: `deal/sim/`. Read `01-contracts.md` and `02-world-personas.md` first. You own determinism: nothing in your folder may use randomness except the seeded `rng`.

## Tasks (minutes 5 to 28)

- [ ] **Min 5 to 8. Unblock the others first.** Commit `make_world(seed)` returning a hard-coded world (seed 0) with 1 target account, 1 namesake, 3 contacts and 2 events. Commit `Sim` with `observe`, `apply`, `end_day`, `finish` that log steps and return empty outcomes. Push. Ishaan and Youhanna build on these.
- [ ] **Min 8 to 13. `personas.py`.** The 8 personas as a dict of parameter dicts (section 1 of the world doc). Add `PERSONA_BY_ROLE`.
- [ ] **Min 8 to 13. `corner_cases.py`.** A registry: `CC[id] = (min_level, weight, inject_fn)`, where `inject_fn(rng, world_parts) -> list[Event]`. The same for ambiguous intents `A1..A9` (it writes `hidden.true_intents`) and same-name plants `N1..N5`. Start with CC01, CC02, CC03, CC04, CC09, CC10, CC17, CC21, A3, A8, N1, N2, N3. Add the rest if time allows.
- [ ] **Min 13 to 18. `seed.py`.** The seeding algorithm in section 5, including twins (seed + 100000) for CC01 and CC02, namesake `canaries`, stratified round-robin CC coverage across seeds, and `reserve_corner_cases` for continuous reactive pushing. Name pools: about 20 first names and 20 last names, so same-name collisions are planted on purpose and do not happen by accident.
- [ ] **Min 18 to 25. `buyer.py`.** Buyer rules from section 6, in contact-id order. Reply templates are one line each, filled from state, and each reply carries a `Message.id` that the grader can reference. Enforce `addresses_pain` requires a valid discovered `pain_source_id`. Fire reactive corner cases from `reserve_corner_cases` on milestones (high trust, EB meeting, first quote, or 4 quiet business days) and log them in `log.triggered_corner_cases`. `crm_snapshot` in each observation includes the namesake's records; `oracle_by_day` holds the true CRM; `finish()` computes both binary outcomes and continuous `deal_score` in `[0, 1]`.
- [ ] **Min 25 to 28. `replay.py`.** **Dependency-aware** replay of `Sim` with cached actions: dropping `drop_step_ids` tracks lost unlocks (facts/`source_id`s, contacts, approvals) and invalidates downstream cached steps that depend on them, preventing broken open-loop causality. `effects(world, log, decisive_step_ids)` reports the delta on continuous `deal_score` (avoiding binary threshold-cliff all-zeros/ties) plus binary outcomes.

## Tests (write them as you go; 2 minutes total)

```python
def test_deterministic():
    w = make_world(7, level=5)
    assert w == make_world(7, level=5)
def test_same_actions_same_log():   # run the scripted A1 twice, compare JSON
def test_twins_differ_in_one_flag(): # make_world(3) vs make_world(100003)
def test_levels_scale():             # len(corner_cases) grows with level; N1 present at level >= 2
def test_reactive_cc_and_canaries(): # milestone triggers reserve_corner_cases; canaries non-empty
def test_dependency_replay():        # dropping an unlock step invalidates dependent downstream steps
```

## Integration (minutes 28 to 35)

Run `python -m deal.run --arm C --seeds 0-19 --level 5`. Every world C fails gets dropped and logged in `results/dropped.txt`. If more than 4 of 20 are dropped, the problem is the rules, not C: tell Youhanna which corner case C missed. Also verify `A1 > A0` on average across kept seeds.

## Do not

- Call an LLM anywhere in `sim/`.
- Let iteration order of a dict or set decide an outcome.
- Schedule events on weekends (`day % 7 in (5, 6)`).
