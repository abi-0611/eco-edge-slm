# EcoEdge-SLM

**Energy-aware adaptive SLM orchestrator for smart agriculture, on real edge hardware under ₹3,500.**

EcoEdge-SLM is a hybrid real + simulated edge-AI fleet (2× ESP32 + 1× Raspberry Pi Zero 2 W + 8× EdgeSimPy virtual nodes) governed by a **PPO reinforcement-learning orchestrator** that decides — per task, per node — between five execution actions: `local_full`, `local_quant`, `offload_peer`, `buffer`, `defer_cloud`. The reward jointly penalises energy + latency and rewards accuracy + completion, yielding **~30–50% lower energy and higher uptime** than any static baseline under realistic packet-loss scenarios.

---

## Repository structure

```
ecoedge-slm/
├── broker/ecoedge.conf              # Mosquitto config            (PHASE 1)
├── esp32/
│   ├── platformio.ini
│   └── src/main.cpp                 # ESP32 firmware              (PHASE 2)
├── pi/
│   ├── slm_inference.py             # Pi llama.cpp service        (PHASE 3)
│   └── requirements.txt
├── sim/
│   └── edgesim_bridge.py            # EdgeSimPy hybrid bridge     (PHASE 4)
├── orchestrator/
│   ├── rl_agent.py                  # PPO env + train + serve     (PHASE 5)
│   └── env.py                       # re-export of EcoEdgeEnv
├── dashboard/
│   └── app.py                       # Streamlit live UI           (PHASE 6)
├── launcher/
│   └── main.py                      # one-command launcher        (PHASE 7)
├── tests/
│   ├── baselines.py                 # auto baseline sweep         (PHASE 8)
│   ├── outage_injector.py
│   ├── power_log.py
│   ├── analyze_results.py
│   └── README_runbook.md
├── tinyml/
│   └── train.py                     # TFLite-Micro anomaly model  (PHASE 8.5)
├── models/                          # ppo_ecoedge.zip + SmolLM2 GGUF
├── logs/                            # CSVs + PNGs (gitignored)
├── docs/
│   ├── architecture.md
│   ├── orchestrator.md
│   ├── experiments.md
│   └── limitations.md
├── requirements.txt                 # laptop-side Python deps
└── README.md
```

---

## Architecture (text diagram)

```
                ┌────────────────────────────┐
                │    Mosquitto MQTT Broker   │  (laptop, port 1883)
                └─────────────┬──────────────┘
                              │
   ┌──────────────────────────┼─────────────────────────────────────┐
   │                          │                                     │
[Real ESP32-01]          [Real ESP32-02]                  [EdgeSimPy bridge]
  DHT11 GPIO4              DHT11 GPIO4                       sim/edgesim_bridge.py
  TinyML rule              TinyML rule                       8× virtual farm nodes
  WiFi MQTT                WiFi MQTT                         (battery, RSSI, loss)
   │                          │                                     │
   └─────── ecoedge/node/+/telemetry, +/anomaly, +/status ──────────┘
                              │
                              ▼
              ┌───────────────────────────────┐
              │    Orchestrator (PPO, SB3)    │  rl_agent.py
              │  state -> action -> cmd       │
              │  publishes ecoedge/.../cmd    │
              │  logs decisions.csv           │
              └─────────────┬─────────────────┘
                            │
            ┌───────────────┴───────────────────┐
            ▼                                   ▼
   ecoedge/<ns>/<id>/cmd                ecoedge/orchestrator/decision
       (downlink to nodes)                      │
                                                ▼
                                ┌────────────────────────────┐
                                │  Streamlit dashboard       │
                                │  (fleet, charts, controls) │
                                └────────────────────────────┘
                              │
                              ▼
                ┌────────────────────────────┐
                │ Pi Zero 2 W                │   pi/slm_inference.py
                │ llama.cpp + SmolLM2-135M   │
                │ rolling window aggregator  │
                │ -> ecoedge/pi/advice       │
                │ -> ecoedge/orchestrator/   │
                │     result (ground truth)  │
                └────────────────────────────┘
```

---

## Orchestrator — state, action, reward (cheat-sheet)

**Observation (5-d float, [0,1])**

| idx | feature        | source                                         |
|----:|----------------|------------------------------------------------|
| 0   | battery        | sim status `/status.battery` (real = 1.0)      |
| 1   | rssi_norm      | telemetry `rssi`, mapped (rssi+100)/50         |
| 2   | queue          | per-node buffer fill, /20                      |
| 3   | temp_var       | rolling variance over last 5 temps, /10        |
| 4   | loss_rate      | EMA of dropped/sent per node                   |

**Action (Discrete(5))**
`local_full | local_quant | offload_peer | buffer | defer_cloud`

**Reward**
```
r = -0.01 * energy_mJ
    -0.001 * latency_ms
    +5.0   * 1[accurate]
    +3.0   * 1[completed]
    -10.0  * 1[dropped]
```

Energy / latency lookup tables live in BOTH `sim/edgesim_bridge.py` and `orchestrator/rl_agent.py` — keep them in sync after every power-meter recalibration.

---

## Quick start (laptop)

```bash
git clone https://github.com/<you>/ecoedge-slm.git
cd ecoedge-slm

python -m venv .venv
# Linux/Mac
source .venv/bin/activate
# Windows
.venv\Scripts\activate
pip install -r requirements.txt

# Mosquitto broker (PHASE 1 section 1.4)
# Linux: sudo cp broker/ecoedge.conf /etc/mosquitto/conf.d/ && sudo systemctl restart mosquitto
# Windows/Mac: from repo root, `mosquitto -c broker/ecoedge.conf -v` (or point the service at that file).
# If you see "Only one usage of each socket address" on Windows, another broker is on 1883 — run
# `Stop-Service mosquitto` in an elevated PowerShell, or use the already-running instance if it allows anonymous clients.

python orchestrator/rl_agent.py train --steps 80000 --out models/ppo_ecoedge.zip
python launcher/main.py --policy ppo
# Open http://localhost:8501
```

## Quick start (Raspberry Pi)

```bash
ssh pi@ecoedge-pi.local
source ~/ecoedge_venv/bin/activate
python ~/slm_inference.py --broker 192.168.1.100 \
    --model ~/models/smollm2-135m-instruct-q4_k_m.gguf \
    --llama ~/llama.cpp/build/bin/llama-cli
```

## Quick start (ESP32 × 2)

```bash
cd esp32
# Edit src/main.cpp: WIFI_SSID / WIFI_PASS / MQTT_BROKER
pio run -e node01 -t upload -t monitor
pio run -e node02 -t upload -t monitor
```

---

## Demo script (3 minutes flat)

| t (mm:ss) | Action |
|-----------|--------|
| 0:00–0:20 | **Hook.** "Edge-AI deployments waste up to half the battery on wrong routing decisions. EcoEdge-SLM saves 30–50% of that energy on real ₹3,500 hardware." |
| 0:20–0:45 | **Hardware pan.** 2 ESP32+DHT11, Pi with heatsink, laptop with broker + dashboard. State component costs. |
| 0:45–1:15 | **Architecture.** Overlay the text diagram above. Explain the unified MQTT bus and PPO action space. |
| 1:15–2:00 | **Live demo.** Open dashboard. Click "60 s @ 100%" outage. Narrate: Cloud-Only baseline collapses; PPO shifts toward `buffer` / `local_quant`, then drains queue on recovery. |
| 2:00–2:30 | **Results.** Show `logs/comparison.csv` and `logs/energy_per_task.png`. Call out the % deltas. |
| 2:30–3:00 | **Close.** Team credits, cite EdgeSimPy / llama.cpp / SmolLM / Espressif / SB3. Dashboard back to all-green. |

---

## Free / open-source stack

| Component                    | Project                  | License     |
|------------------------------|--------------------------|-------------|
| MQTT broker                  | Eclipse Mosquitto        | EPL/EDL     |
| Edge simulator               | EdgeSimPy + SimPy        | MIT         |
| RL framework                 | Stable-Baselines3        | MIT         |
| RL env spec                  | Gymnasium                | MIT         |
| SLM runtime                  | llama.cpp                | MIT         |
| Quantized SLM                | SmolLM2-135M-Instruct    | Apache 2.0  |
| TinyML training              | TensorFlow / TFLite-Micro| Apache 2.0  |
| MQTT client (Py)             | paho-mqtt                | EPL/EDL     |
| MQTT client (C++)            | knolleary/PubSubClient   | MIT         |
| Dashboard                    | Streamlit                | Apache 2.0  |

No paid APIs. No proprietary toolchains.

---

## Further reading

- [docs/architecture.md](docs/architecture.md) — topology + MQTT topic taxonomy
- [docs/orchestrator.md](docs/orchestrator.md) — state/action/reward derivation
- [docs/experiments.md](docs/experiments.md) — E1–E7 matrix and expected deltas
- [docs/limitations.md](docs/limitations.md) — honest caveats for the report

---

## Citation

```
@misc{ecoedge_slm_2026,
  title  = {EcoEdge-SLM: Energy-Aware Adaptive SLM Orchestration for Edge IoT},
  author = {<Team Members>},
  year   = {2026},
  note   = {Hybrid real+simulated prototype, total hardware cost < INR 3500}
}
```

Built free. Built measurable. Built to win.
