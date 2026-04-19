# EcoEdge-SLM

Hybrid real + simulated edge fleet with an adaptive RL orchestrator and an on-device SLM for irrigation advice.

## Layout

- `broker/` — Mosquitto config (`ecoedge.conf`)
- `esp32/` — PlatformIO project for the two ESP32 sensor nodes (PHASE 2)
- `pi/` — Raspberry Pi Zero 2 W SLM inference service (PHASE 3)
- `sim/` — EdgeSimPy bridge for virtual nodes (PHASE 4)
- `orchestrator/` — RL agent + gym env (PHASE 5)
- `dashboard/` — Streamlit live view (PHASE 6)
- `launcher/` — top-level process launcher (PHASE 7)
- `tests/` — baselines & power logging (PHASE 8)
- `logs/`, `models/` — runtime artifacts

## Quickstart (laptop)

```bash
python -m venv .venv
# Linux/Mac
source .venv/bin/activate
# Windows
.venv\Scripts\activate
pip install -r requirements.txt
```

## MQTT topic taxonomy

```
ecoedge/
  node/<node_id>/telemetry | status | anomaly | cmd
  sim/<vid>/telemetry | status
  pi/advice | status
  orchestrator/decision | result
  experiment/control
```
