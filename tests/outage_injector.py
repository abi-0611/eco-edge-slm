#!/usr/bin/env python3
"""Publish a deterministic outage timeline so experiments are reproducible."""
import argparse
import json
import time

import paho.mqtt.client as mqtt

# E7 - adaptive: clean -> 50% loss for 5 min -> clean
E7_TIMELINE = [
    (0,    {"type": "outage", "duration_s": 1,   "loss_rate": 0.0}),
    (300,  {"type": "outage", "duration_s": 300, "loss_rate": 0.5}),
    (610,  {"type": "outage", "duration_s": 1,   "loss_rate": 0.0}),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker",   default="localhost")
    ap.add_argument("--scenario", default="E7",
                    choices=["E3", "E4", "E6", "E7"])
    a = ap.parse_args()

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="exp-driver")
    c.connect(a.broker, 1883, 60)
    c.loop_start()

    if a.scenario in ("E3", "E4", "E6"):
        c.publish("ecoedge/experiment/control",
                  json.dumps({"type": "outage", "duration_s": 1800, "loss_rate": 0.5}),
                  qos=1)
        print(f"{a.scenario}: 30 min @ 50% loss injected")
    else:  # E7
        t0 = time.time()
        for t, msg in E7_TIMELINE:
            wait = max(0, t - (time.time() - t0))
            time.sleep(wait)
            c.publish("ecoedge/experiment/control", json.dumps(msg), qos=1)
            print(f"t={int(time.time()-t0):4d}s  -> {msg}")

    time.sleep(2)
    c.loop_stop()
    c.disconnect()


if __name__ == "__main__":
    main()
