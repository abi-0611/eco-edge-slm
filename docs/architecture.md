# Architecture

See the text diagram in [README.md](../README.md#architecture-text-diagram) for the system topology.

## MQTT topic taxonomy (canonical, committed once)

```
ecoedge/
├── node/<node_id>/telemetry      # raw temp/hum from real ESP32         QoS 1
├── node/<node_id>/status         # battery, RSSI, uptime heartbeat      QoS 0
├── node/<node_id>/anomaly        # TinyML verdict from ESP32            QoS 1
├── node/<node_id>/cmd            # downlink: orchestrator -> node       QoS 1
├── sim/<vid>/telemetry           # EdgeSimPy virtual nodes              QoS 1
├── sim/<vid>/status              # virtual battery / sim packet loss    QoS 0
├── pi/advice                     # llama.cpp SLM irrigation advice      QoS 1
├── pi/status                     # Pi heartbeat, RAM, temp              QoS 0
├── orchestrator/decision         # action chosen, features, reward      QoS 0
├── orchestrator/result           # ground-truth completion + latency    QoS 1
└── experiment/control            # outage toggle, baseline switch       QoS 1
```

## Canonical message envelope (JSON, used everywhere)

```json
{
  "node": "esp32-node-01",
  "ts": 1745000000123,
  "seq": 42,
  "temp": 30.4,
  "hum": 58.2,
  "rssi": -67,
  "battery": 88.5,
  "sim": false
}
```

Commands:
```json
{ "action": "local_quant", "deadline_ms": 1500 }
```

Decisions:
```json
{
  "node": "esp32-node-01",
  "action": "offload_peer",
  "features": [0.88, 0.66, 0.0, 0.12, 0.05],
  "reward": 2.31,
  "ts": 1745000001234
}
```

## Why one unified bus

Real ESP32s and EdgeSimPy virtual nodes publish **the same envelope** on sibling
topics (`ecoedge/node/+/telemetry` vs `ecoedge/sim/+/telemetry`). The
orchestrator subscribes to both and applies one policy. This means:

- Baselines generated in sim are directly comparable to real-hardware runs.
- Outage injection (`ecoedge/experiment/control`) can target either namespace
  or both, uniformly.
- The dashboard needs zero special-casing between real and virtual nodes.
