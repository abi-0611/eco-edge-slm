# Orchestrator — PPO derivation

## Action space (Discrete(5))

| idx | action         | semantics                                                        |
|----:|----------------|------------------------------------------------------------------|
| 0   | `local_full`   | full sense + classify + publish                                  |
| 1   | `local_quant`  | threshold-only fast path (only publish on anomaly)               |
| 2   | `offload_peer` | raw to Pi, no local classify                                     |
| 3   | `buffer`       | drop into ring buffer, retry next tick                           |
| 4   | `defer_cloud`  | publish to `ecoedge/cloud/queue` for later upload                |

## Observation (5-d float in [0, 1])

| idx | feature     | derivation                                                     |
|----:|-------------|----------------------------------------------------------------|
| 0   | `battery`   | sim: `/status.battery / 100`. Real ESP32 (mains): 1.0          |
| 1   | `rssi_norm` | `clip((rssi + 100) / 50, 0, 1)`                                |
| 2   | `queue`     | `clip(queued / 20, 0, 1)`                                      |
| 3   | `temp_var`  | `clip(var(last 5 temps) / 10, 0, 1)`                           |
| 4   | `loss_rate` | `lost / max(sent, 1)` per node (EMA over window)               |

## Reward

```
r = -0.01  * energy_mJ            # push toward cheap actions
    -0.001 * latency_ms           # push toward snappy actions
    +5.0   * 1[accurate]          # reward correct classification
    +3.0   * 1[completed]         # reward any successful delivery
    -10.0  * 1[dropped]           # heavy penalty for known-dropped
```

## Energy / latency lookup (must stay in sync with sim)

| action        | energy (mJ) | latency (ms) | completion heuristic                 |
|---------------|------------:|-------------:|--------------------------------------|
| local_full    | 180         | 800          | 100% (always)                        |
| local_quant   | 90          | 400          | 100%, ~90% accurate                  |
| offload_peer  | 140         | 600          | depends on link quality              |
| buffer        | 20          | 50           | deferred, 0 accuracy now             |
| defer_cloud   | 60          | 1500         | degraded by `loss_rate * 0.5`        |

Live in both `sim/edgesim_bridge.py` (`ENERGY_MJ_PER_MSG`) and
`orchestrator/rl_agent.py` (`ENERGY_MJ`). Update both after power-meter
recalibration (see `tests/power_log.py`), then retrain PPO.

## Training

```
python orchestrator/rl_agent.py train --steps 80000 --out models/ppo_ecoedge.zip
```

- 4 parallel SimPy-free envs (pure-Python)
- `MlpPolicy` with two 64-unit hidden layers
- γ = 0.95, lr = 3e-4, batch = 128, n_steps = 512, entropy coef = 0.01

A 20-episode deterministic evaluation prints mean/std/min/max at the end.

## Baselines (no training) for ablation

- `static_local`: always `local_full`
- `cloud_only`:  always `defer_cloud`
- `naive_buffer`: `buffer` when RSSI < 0.4, else `local_full`

Invoke via `--policy <name>` at serve time.
