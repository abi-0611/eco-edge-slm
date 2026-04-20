#!/usr/bin/env python3
"""
EcoEdge-SLM - PHASE 3 - Raspberry Pi SLM Inference Service
Runs on: Raspberry Pi Zero 2 W (512 MB RAM)
Stack:   paho-mqtt + llama.cpp (subprocess) + SmolLM2-135M-Instruct GGUF

RUN
  python3 pi/slm_inference.py \
      --broker 192.168.1.100 \
      --model  /home/pi/models/smollm2-135m-instruct-q4_k_m.gguf \
      --llama  /home/pi/llama.cpp/build/bin/llama-cli
"""

from __future__ import annotations
import argparse
import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Deque, Dict

import paho.mqtt.client as mqtt

try:
    import psutil
except ImportError:
    psutil = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [pi-slm] %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("pi-slm")


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="EcoEdge-SLM Pi inference service")
    ap.add_argument("--broker", default=os.environ.get("ECOEDGE_BROKER", "localhost"))
    ap.add_argument("--port",   default=1883, type=int)
    ap.add_argument("--model",  default=os.path.expanduser(
        "~/models/smollm2-135m-instruct-q4_k_m.gguf"))
    ap.add_argument("--llama",  default=os.path.expanduser(
        "~/llama.cpp/build/bin/llama-cli"))
    ap.add_argument("--window", default=5, type=int,
                    help="rolling samples per node before generating advice")
    ap.add_argument("--max-tokens", default=40, type=int)
    ap.add_argument("--threads",    default=4,  type=int)
    ap.add_argument("--temp",       default=0.3, type=float)
    ap.add_argument("--llm-timeout", default=60, type=int,
                    help="seconds before falling back to rule-based advisor")
    ap.add_argument("--client-id",  default="ecoedge-pi")
    return ap.parse_args()


@dataclass
class NodeState:
    samples: Deque[dict] = field(default_factory=lambda: deque(maxlen=8))
    last_advice_ts: float = 0.0
    pending_for_pi: bool = False


def rule_based_advice(temp: float, hum: float) -> str:
    if temp >= 35 and hum < 35:
        return "Heat + low humidity: irrigate now, prefer drip to reduce evaporation."
    if temp >= 35:
        return "High temperature: schedule irrigation within next hour."
    if hum < 25:
        return "Very dry air: light foliar irrigation; check soil moisture."
    if hum > 88 and temp < 20:
        return "Cold and damp: skip irrigation; risk of fungal disease."
    if temp < 10:
        return "Cold spell: hold irrigation; protect crops from frost."
    return "Conditions stable: maintain current irrigation schedule."


def _extract_advice(stdout: str, stderr: str) -> str:
    """Pull the first content line that follows 'Advice:' in llama-cli output."""
    combined = stdout + "\n" + stderr
    marker   = "Advice:"
    if marker in combined:
        after = combined.split(marker)[-1]
    else:
        after = stdout  # fallback: use raw stdout
    for raw in after.split("\n"):
        line = raw.strip().lstrip("> ").strip('"').strip("'").strip()
        # Skip blank lines, stat lines, build/model headers
        if (not line
                or line.startswith("[")
                or line.startswith("build")
                or line.startswith("model")
                or line.startswith("llama")):
            continue
        return line
    return ""


class LlamaRunner:
    """One-at-a-time llama-cli invocation. Pi has 512 MB RAM."""

    PROMPT = (
        "You are a concise agriculture advisor. Given averaged sensor readings, "
        "give ONE short irrigation recommendation in 18 words max.\n"
        "Readings: temp_avg={t:.1f}C hum_avg={h:.1f}% anomaly_rate={a:.0%}\n"
        "Advice:")

    def __init__(self, llama_bin: str, model_path: str,
                 max_tokens: int, threads: int, temp: float, timeout_s: int):
        self.llama_bin  = llama_bin
        self.model_path = model_path
        self.max_tokens = max_tokens
        self.threads    = threads
        self.temp       = temp
        self.timeout_s  = timeout_s
        self.lock       = threading.Lock()
        self.available  = self._verify()

    def _verify(self) -> bool:
        ok = os.path.isfile(self.llama_bin) and os.path.isfile(self.model_path)
        if not ok:
            log.warning("llama bin (%s) or model (%s) missing - rule-fallback only",
                        self.llama_bin, self.model_path)
        return ok

    def generate(self, t: float, h: float, anomaly_rate: float) -> tuple[str, float]:
        if not self.available:
            return rule_based_advice(t, h), 0.0
        prompt = self.PROMPT.format(t=t, h=h, a=anomaly_rate)
        start  = time.monotonic()
        with self.lock:
            try:
                proc = subprocess.run(
                    [self.llama_bin,
                     "-m", self.model_path,
                     "-p", prompt,
                     "-n", str(self.max_tokens),
                     "-t", str(self.threads),
                     "--temp", str(self.temp),
                     "--repeat-penalty", "1.2"],
                    # input="" sends EOF to stdin immediately → exits interactive mode
                    input="",
                    capture_output=True, text=True, timeout=self.timeout_s,
                )
            except subprocess.TimeoutExpired:
                log.error("llama.cpp timeout (%.0fs); falling back", self.timeout_s)
                return rule_based_advice(t, h), float(self.timeout_s)
            except Exception as e:
                log.exception("llama.cpp error: %s", e)
                return rule_based_advice(t, h), time.monotonic() - start
        latency = time.monotonic() - start
        text = _extract_advice(proc.stdout or "", proc.stderr or "")
        if not text:
            text = rule_based_advice(t, h)
        return text, latency


class PiInferenceService:
    def __init__(self, args: argparse.Namespace):
        self.args   = args
        self.runner = LlamaRunner(args.llama, args.model,
                                  args.max_tokens, args.threads,
                                  args.temp, args.llm_timeout)
        self.nodes: Dict[str, NodeState] = defaultdict(NodeState)
        self.work_q: queue.Queue = queue.Queue(maxsize=64)
        self.stop_evt = threading.Event()
        self.client   = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                    client_id=args.client_id)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message

    def _on_connect(self, c, userdata, flags, rc, properties=None):
        log.info("MQTT connected rc=%s", rc)
        c.subscribe("ecoedge/node/+/telemetry", qos=1)
        c.subscribe("ecoedge/sim/+/telemetry",  qos=1)
        c.subscribe("ecoedge/node/+/anomaly",   qos=1)
        c.subscribe("ecoedge/orchestrator/decision", qos=0)

    def _on_message(self, c, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except Exception:
            log.warning("malformed payload on %s", msg.topic)
            return

        if msg.topic.endswith("/telemetry"):
            self._on_telemetry(payload)
        elif msg.topic.endswith("/anomaly"):
            self._on_anomaly(payload)
        elif msg.topic == "ecoedge/orchestrator/decision":
            self._on_decision(payload)

    def _on_telemetry(self, d: dict):
        nid = d.get("node"); t = d.get("temp"); h = d.get("hum")
        if not (nid and isinstance(t, (int, float)) and isinstance(h, (int, float))):
            return
        st = self.nodes[nid]
        st.samples.append(d)
        if len(st.samples) >= self.args.window:
            if st.pending_for_pi or (len(st.samples) % self.args.window == 0):
                st.pending_for_pi = False
                self._enqueue_inference(nid)

    def _on_anomaly(self, d: dict):
        log.debug("anomaly %s -> %s", d.get("node"), d.get("anomaly"))

    def _on_decision(self, d: dict):
        nid    = d.get("node")
        action = d.get("action")
        if nid and action in ("offload_peer", "local_full", "defer_cloud"):
            self.nodes[nid].pending_for_pi = True

    def _enqueue_inference(self, node_id: str):
        try:
            self.work_q.put_nowait(node_id)
        except queue.Full:
            log.warning("work queue full - dropping advice for %s", node_id)

    def _worker_loop(self):
        log.info("inference worker started (model=%s)",
                 os.path.basename(self.args.model))
        while not self.stop_evt.is_set():
            try:
                nid = self.work_q.get(timeout=1.0)
            except queue.Empty:
                continue
            self._do_inference(nid)

    def _do_inference(self, nid: str):
        st = self.nodes[nid]
        if not st.samples:
            return
        ts = [s["temp"] for s in st.samples if "temp" in s]
        hs = [s["hum"]  for s in st.samples if "hum"  in s]
        if not ts or not hs:
            return
        avg_t = sum(ts) / len(ts)
        avg_h = sum(hs) / len(hs)
        anom  = sum(1 for s in st.samples
                    if s.get("temp", 25) > 38 or s.get("hum", 50) < 20) / len(st.samples)

        advice, latency = self.runner.generate(avg_t, avg_h, anom)
        st.last_advice_ts = time.time()

        out = {
            "node":      nid,
            "advice":    advice,
            "avg_t":     round(avg_t, 2),
            "avg_h":     round(avg_h, 2),
            "anom_rate": round(anom, 3),
            "latency_s": round(latency, 3),
            "ts":        int(time.time() * 1000),
        }
        self.client.publish("ecoedge/pi/advice",
                            json.dumps(out), qos=1, retain=False)
        self.client.publish("ecoedge/orchestrator/result", json.dumps({
            "node": nid, "ok": True,
            "latency_ms": int(latency * 1000),
            "where": "pi", "ts": out["ts"],
        }), qos=1)
        log.info("advice %s (%.2fs) -> %s", nid, latency, advice[:60])

    def _heartbeat_loop(self):
        while not self.stop_evt.is_set():
            try:
                hb = {
                    "ts":        int(time.time() * 1000),
                    "queue":     self.work_q.qsize(),
                    "tracked":   len(self.nodes),
                    "model":     os.path.basename(self.args.model),
                    "llm_avail": self.runner.available,
                }
                if psutil:
                    hb["cpu_pct"] = psutil.cpu_percent(interval=None)
                    hb["ram_mb"]  = round(psutil.virtual_memory().used / 1e6, 1)
                try:
                    with open("/sys/class/thermal/thermal_zone0/temp") as f:
                        hb["cpu_c"] = round(int(f.read().strip()) / 1000.0, 1)
                except Exception:
                    pass
                self.client.publish("ecoedge/pi/status",
                                    json.dumps(hb), qos=0, retain=True)
            except Exception:
                log.exception("heartbeat error")
            self.stop_evt.wait(30)

    def start(self):
        self.client.connect(self.args.broker, self.args.port, keepalive=60)
        self.client.loop_start()
        threading.Thread(target=self._worker_loop,    daemon=True).start()
        threading.Thread(target=self._heartbeat_loop, daemon=True).start()
        log.info("Pi inference service running. Ctrl+C to stop.")

    def stop(self):
        log.info("stopping...")
        self.stop_evt.set()
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:
            pass


def main():
    args = parse_args()
    svc  = PiInferenceService(args)

    def _sig(_s, _f):
        svc.stop(); sys.exit(0)
    signal.signal(signal.SIGINT,  _sig)
    signal.signal(signal.SIGTERM, _sig)

    svc.start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
