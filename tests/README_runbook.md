# EcoEdge-SLM - Experiment Runbook (Phase 8)

All commands assume the project venv is active and you are in the project root
(`ecoedge-slm/`). The laptop hosts the MQTT broker.

## Prereqs
- Broker running: `mosquitto -c broker/ecoedge.conf` (or the installed service)
- PPO trained: `python orchestrator/rl_agent.py train --steps 80000`
- Bridge running in another terminal: `python sim/edgesim_bridge.py --broker localhost --num 8`
- ESP32 nodes optional (sim-only works end-to-end)

## E1-E7 acceptance matrix

| Exp | Policy        | Outage       | Duration | Produces                              |
|-----|---------------|--------------|----------|---------------------------------------|
| E1  | static_local  | none         | 30 min   | `logs/decisions_static_local.csv`     |
| E2  | cloud_only    | none         | 30 min   | `logs/decisions_cloud_only.csv`       |
| E3  | cloud_only    | 50% steady   | 30 min   | re-run E2 after scenario E3 injection |
| E4  | naive_buffer  | 50% steady   | 30 min   | `logs/decisions_naive_buffer.csv`     |
| E5  | ppo           | none         | 30 min   | `logs/decisions_ppo.csv`              |
| E6  | ppo           | 50% steady   | 30 min   | re-run E5 with scenario E6            |
| E7  | ppo           | 0 -> 50 -> 0 | 11 min   | re-run E5 with scenario E7            |

### Clean baseline sweep (E1, E2, E4, E5)
```
python tests/baselines.py --minutes 30
```

### With an outage (E3, E6, E7)
In a separate terminal, start the target policy:
```
python orchestrator/rl_agent.py serve --policy ppo \
    --log-csv logs/decisions_ppo.csv \
    --model   models/ppo_ecoedge.zip
```
Then in another terminal, drive the outage:
```
python tests/outage_injector.py --scenario E6
python tests/outage_injector.py --scenario E7
```

### Analyse
```
python tests/analyze_results.py
# -> logs/comparison.csv, logs/energy_per_task.png, logs/completion_rate.png
```

## Power measurement (optional)
Per action, measure one ESP32 while it is pinned to that action:
```
python tests/power_log.py --action local_full --seconds 120 --manual
python tests/power_log.py --action local_quant --seconds 120 --serial COM7
```
Update `ENERGY_MJ_PER_MSG` in `sim/edgesim_bridge.py` and `ENERGY_MJ` in
`orchestrator/rl_agent.py` with the measured numbers, then retrain PPO.

## Common pitfalls
- All policies look identical -> bridge not running or wrong broker IP.
  Check: `mosquitto_sub -h <broker> -t 'ecoedge/orchestrator/decision' -v`.
- PPO worse than baselines -> reward weights wrong OR undertrained. Retrain
  with `--steps 200000`. Verify env energy/latency tables match live ones.
- Power meter shows 0 mA -> meter is in parallel, not series.
- Dashboard energy chart empty -> files must be named
  `logs/decisions_<policy>.csv` exactly.
