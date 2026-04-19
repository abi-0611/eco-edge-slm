#!/usr/bin/env python3
"""
EcoEdge-SLM - PHASE 4 - EdgeSimPy Simulator + Hybrid Real/Sim Bridge
Runs on: Laptop (CPython 3.11), inside the project venv

RUN
  python sim/edgesim_bridge.py --broker localhost --num 8 --seed 42
  python sim/edgesim_bridge.py --broker localhost --num 8 --force-loss 0.5
"""

from __future__ import annotations
import argparse
import json
import logging
import math
import os
import random
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Dict

import simpy
import paho.mqtt.client as mqtt

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [bridge] %(levelname)s %(message)s",
                    datefmt="%H:%M:%S")
log = logging.getLogger("bridge")

ENERGY_MJ_PER_MSG = {
    "local_full":   180.0,
    "local_quant":   90.0,
    "offload_peer": 140.0,
    "buffer":        20.0,
    "defer_cloud":   60.0,
}

BATTERY_DRAIN = {
    "local_full":   0.05,
    "local_quant":  0.025,
    "offload_peer": 0.04,
    "buffer":       0.005,
    "defer_cloud":  0.02,
}


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="EcoEdge-SLM EdgeSimPy bridge")
    ap.add_argument("--broker",      default=os.environ.get("ECOEDGE_BROKER", "localhost"))
    ap.add_argument("--port",        default=1883, type=int)
    ap.add_argument("--num",         default=8,    type=int, help="virtual nodes")
    ap.add_argument("--tick-real-s", default=5.0,  type=float,
                    help="wall-clock seconds per simulated 30 s")
    ap.add_argument("--seed",        default=42,   type=int)
    ap.add_argument("--force-loss",  default=None, type=float,
                    help="override per-node loss rate, e.g. 0.5")
    ap.add_argument("--client-id",   default="sim-bridge")
    return ap.parse_args()


def git_commit_short() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL).decode().strip()
    except Exception:
        return "nogit"


def diurnal_temp(hour: float, base: float) -> float:
    return base + 4.0 * math.sin(math.pi * (hour - 6) / 12.0)


@dataclass
class VirtualNodeState:
    nid: str
    base_temp: float
    base_hum:  float
    packet_loss: float
    battery: float = 100.0
    action: str = "local_full"
    queued: int  = 0
    energy_mj_total: float = 0.0
    msgs_sent: int = 0


class HybridBridge:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        random.seed(args.seed)

        self.env = simpy.Environment()
        self.nodes: Dict[str, VirtualNodeState] = {}
        self._build_nodes()

        self.outage_until: float = 0.0
        self.outage_loss: float  = 0.0

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=args.client_id)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.stop_evt = threading.Event()

    def _build_nodes(self):
        for i in range(self.args.num):
            nid = f"sim-node-{i:02d}"
            st  = VirtualNodeState(
                nid=nid,
                base_temp=random.uniform(22.0, 33.0),
                base_hum =random.uniform(40.0, 75.0),
                packet_loss=(self.args.force_loss
                             if self.args.force_loss is not None
                             else random.uniform(0.0, 0.20)),
                battery=random.uniform(70.0, 100.0),
            )
            self.nodes[nid] = st
            self.env.process(self._node_process(st))

    def _on_connect(self, c, u, f, rc, props=None):
        log.info("MQTT connected rc=%s - git=%s, %d virtual nodes",
                 rc, git_commit_short(), self.args.num)
        c.subscribe("ecoedge/sim/+/cmd",          qos=1)
        c.subscribe("ecoedge/experiment/control", qos=1)

    def _on_message(self, c, u, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except Exception:
            return

        if msg.topic == "ecoedge/experiment/control":
            self._handle_control(payload)
            return

        parts = msg.topic.split("/")
        if len(parts) == 4 and parts[0] == "ecoedge" and parts[1] == "sim" and parts[3] == "cmd":
            vid = parts[2]
            if vid in self.nodes:
                a = payload.get("action")
                if a in ENERGY_MJ_PER_MSG:
                    self.nodes[vid].action = a

    def _handle_control(self, payload: dict):
        if payload.get("type") == "outage":
            dur  = float(payload.get("duration_s", 30))
            loss = float(payload.get("loss_rate",  1.0))
            self.simulate_network_outage(dur, loss)

    def simulate_network_outage(self, duration_s: float, loss_rate: float = 1.0):
        self.outage_until = time.time() + duration_s
        self.outage_loss  = max(0.0, min(1.0, loss_rate))
        log.warning("OUTAGE injected: %.1fs at loss=%.2f", duration_s, loss_rate)

    def _node_process(self, st: VirtualNodeState):
        while True:
            yield self.env.timeout(30)

            wall_hour = (time.time() / 3600.0) % 24.0
            t = diurnal_temp(wall_hour, st.base_temp) + random.gauss(0, 0.5)
            h = max(20, min(95,
                    st.base_hum - (t - st.base_temp) * 1.5 + random.gauss(0, 2.0)))
            rssi = random.randint(-90, -55)

            drain  = BATTERY_DRAIN.get(st.action, 0.05)
            energy = ENERGY_MJ_PER_MSG.get(st.action, 180.0)
            st.battery = max(0.0, st.battery - drain)
            st.energy_mj_total += energy

            now_wall = time.time()
            in_outage = now_wall < self.outage_until
            effective_loss = self.outage_loss if in_outage else st.packet_loss

            if st.action == "buffer":
                st.queued += 1
                continue

            extra_latency_ms = 1500 if st.action == "defer_cloud" else 0

            if random.random() < effective_loss:
                continue

            msg = {
                "node":    st.nid,
                "ts":      int(now_wall * 1000),
                "seq":     st.msgs_sent + 1,
                "temp":    round(t, 2),
                "hum":     round(h, 2),
                "rssi":    rssi,
                "battery": round(st.battery, 1),
                "action":  st.action,
                "sim":     True,
            }
            try:
                self.client.publish(f"ecoedge/sim/{st.nid}/telemetry",
                                    json.dumps(msg), qos=1, retain=False)
                st.msgs_sent += 1
            except Exception:
                log.exception("publish failed for %s", st.nid)
                continue

            self.client.publish("ecoedge/orchestrator/result", json.dumps({
                "node": st.nid, "ok": True,
                "latency_ms": 200 + extra_latency_ms,
                "energy_mj": energy,
                "battery":   round(st.battery, 1),
                "where":     "sim",
                "ts":        msg["ts"],
            }), qos=1)

            if st.msgs_sent % 5 == 0:
                self.client.publish(f"ecoedge/sim/{st.nid}/status", json.dumps({
                    "node":     st.nid,
                    "battery":  round(st.battery, 1),
                    "queued":   st.queued,
                    "loss":     round(effective_loss, 3),
                    "outage":   in_outage,
                    "energy_mj_total": round(st.energy_mj_total, 1),
                    "msgs":     st.msgs_sent,
                }), qos=0, retain=True)

    def run(self):
        self.client.connect(self.args.broker, self.args.port, keepalive=60)
        self.client.loop_start()

        log.info("Bridge running: %d nodes, tick-real=%.2fs, force_loss=%s",
                 self.args.num, self.args.tick_real_s, self.args.force_loss)

        try:
            while not self.stop_evt.is_set():
                self.env.run(until=self.env.now + 30)
                time.sleep(self.args.tick_real_s)
        finally:
            self.client.loop_stop()
            self.client.disconnect()

    def stop(self):
        self.stop_evt.set()


def main():
    args = parse_args()
    bridge = HybridBridge(args)

    def _sig(_s, _f):
        log.info("Ctrl+C - stopping bridge")
        bridge.stop()
        sys.exit(0)
    signal.signal(signal.SIGINT,  _sig)
    signal.signal(signal.SIGTERM, _sig)

    bridge.run()


if __name__ == "__main__":
    main()
