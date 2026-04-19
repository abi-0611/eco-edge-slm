# Experiments (E1–E7)

The full runbook lives at [tests/README_runbook.md](../tests/README_runbook.md).
This page summarises the matrix and the expected deltas the report cites.

## Matrix

| Exp | Policy        | Outage       | Duration | Output file                              |
|-----|---------------|--------------|----------|------------------------------------------|
| E1  | static_local  | none         | 30 min   | `logs/decisions_static_local.csv`        |
| E2  | cloud_only    | none         | 30 min   | `logs/decisions_cloud_only.csv`          |
| E3  | cloud_only    | 50% steady   | 30 min   | re-run E2 after `outage_injector.py E3`  |
| E4  | naive_buffer  | 50% steady   | 30 min   | `logs/decisions_naive_buffer.csv`        |
| E5  | ppo           | none         | 30 min   | `logs/decisions_ppo.csv`                 |
| E6  | ppo           | 50% steady   | 30 min   | re-run E5 with scenario E6               |
| E7  | ppo           | 0 -> 50 -> 0 | 11 min   | re-run E5 with scenario E7               |

## Expected takeaway

PPO should win on a weighted sum of `(low energy)` × `(high completion)`
against all three baselines, **especially under outage** (E3/E4 vs E6/E7).
Concretely the report targets:

- ~30–50% reduction in `energy_per_task_mJ` vs `static_local` under E6.
- Completion-rate drop under outage:
  - `cloud_only` (E3): large (loss_rate * 0.5 of tasks fail).
  - `naive_buffer` (E4): moderate (buffer fills, tail gets dropped).
  - `ppo` (E6): smallest (policy mixes `buffer` + `local_quant` + `offload_peer`).

## Producing the report artefacts

```
python tests/baselines.py --minutes 30              # E1, E2, E4, E5
python tests/outage_injector.py --scenario E6       # while serve --policy ppo runs
python tests/outage_injector.py --scenario E7
python tests/analyze_results.py
# -> logs/comparison.csv
# -> logs/energy_per_task.png
# -> logs/completion_rate.png
```
