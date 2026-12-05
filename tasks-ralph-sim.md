# Ralph: world seeding and buyer simulator

Folder: `deal/sim/`. Read `01-contracts.md` and `02-world-personas.md` first. You own determinism: nothing in your folder may use randomness except the seeded `rng`.

## Tasks (minutes 5 to 28)

- [ ] **Min 5 to 8. Unblock the others first.** Commit `make_world(seed)` returning a hard-coded world (seed 0) with 1 target account, 1 namesake, 3 contacts and 2 events. Commit `Sim` with `observe`, `apply`, `end_day`, `finish` that log steps and return empty outcomes. Push. Ishaan and Youhanna build on these.
- [ ] **Min 8 to 13. `personas.py`.** The 8 personas as a dict of parameter dicts (section 1 of the world doc). Add `PERSONA_BY_ROLE`.
- [ ] **Min 8 to 13. `corner_cases.py`.** A registry: `CC[id] = (min_level, weight, inject_fn)`, where `inject_fn(rng, world_parts) -> list[Event]`. The same for ambiguous intents `A1..A9` (it writes `hidden.true_intents`) and same-name plants `N1..N5`. Start with CC01, CC02, CC03, CC04, CC09, CC10, CC17, CC21, A3, A8, N1, N2, N3. Add the rest if time allows.
- [ ] **Min 13 to 18. `seed.py`.** The seeding algorithm in section 5, including twins (seed + 100000) for CC01 and CC02. Name pools: about 20 first names and 20 last names, so same-name collisions are planted on purpose and do not happen by accident.
- [ ] **Min 18 to 25. `buyer.py`.** Buyer rules from section 6, in contact-id order. Reply templates are one line each, filled from state, and each reply carries a `Message.id` that the grader can reference. `crm_snapshot` in each observation includes the namesake's records; `oracle_by_day` holds the true CRM.
- [ ] **Min 25 to 28. `replay.py`.** Re-run `Sim` with the cached actions, dropping `drop_step_ids` and substituting `swap`. Add `effects(world, log, decisive_step_ids)`: for each step, the change in each outcome when it is dropped. Decisive steps are those that changed any buyer state.

## Tests (write them as you go; 2 minutes total)

```python
def test_deterministic():
    w = make_world(7, level=5)
    assert w == make_world(7, level=5)
def test_same_actions_same_log():   # run the scripted A1 twice, compare JSON
def test_twins_differ_in_one_flag(): # make_world(3) vs make_world(100003)
def test_levels_scale():             # len(corner_cases) grows with level; N1 present at level >= 2
```

## Integration (minutes 28 to 35)

Run `python -m deal.run --arm C --seeds 0-9 --level 5`. Every world C fails gets dropped and logged in `results/dropped.txt`. If more than 2 of 10 are dropped, the problem is the rules, not C: tell Youhanna which corner case C missed.

## Do not

- Call an LLM anywhere in `sim/`.
- Let iteration order of a dict or set decide an outcome.
- Schedule events on weekends (`day % 7 in (5, 6)`).
