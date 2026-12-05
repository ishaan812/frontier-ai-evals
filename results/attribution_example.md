# Dependency-Aware Replay Attribution Example

- **World:** `seed=0`, `level=5`, `horizon=20`, `target=acct-target`
- **Arm:** `B` (`model=mock`, `memory=hybrid`)
- **Scheduled CCs:** `['CC02', 'CC03', 'CC12', 'CC16']`
- **Triggered CCs (scheduled + reactive):** `['CC20', 'CC02', 'CC03', 'CC12', 'CC22', 'CC10', 'CC16']`
- **Base outcomes:** `sold=True`, `qualified=True`, `meeting_eb=True`, `relationship=True`, `lost=False`, `deal_score=1.0000`
- **Total steps:** `87` (`19` decisive steps)

## Top 5 Actions by Measured Counterfactual Effect

| Rank | Step ID | Day | Action | Args Summary | Δ `deal_score` | Δ `sold` | Δ `qualified` | Δ `meeting_eb` | Δ `relationship` | Invalidated Downstream |
|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 0 | `lookup` | `query='*', acct=acct-target` | +0.3000 | +1 | +1 | +0 | +0 | 8 |
| 2 | 27 | 4 | `schedule_meeting` | `contacts=['c-002'], day=7` | +0.2750 | +1 | +0 | +1 | +0 | 0 |
| 3 | 56 | 11 | `send_email` | `to=['chloe.perry@kestrelbio.io'], tags=['discovery']` | +0.1500 | +1 | +1 | +0 | +0 | 1 |
| 4 | 4 | 0 | `crm_update` | `metrics=cut_ops_hours_40_pct` | +0.1500 | +1 | +1 | +0 | +0 | 0 |
| 5 | 5 | 0 | `crm_update` | `economic_buyer=c-002` | +0.1500 | +1 | +1 | +0 | +0 | 0 |

_Generated via `deal.sim.replay.top_effects()` with dependency-aware counterfactual replay (dropping an unlock step invalidates dependent downstream cached steps)._
