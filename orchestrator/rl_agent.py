#!/usr/bin/env python3
"""
EcoEdge-SLM - PHASE 5 - Adaptive Orchestrator (Stable-Baselines3 PPO)

RUN - TRAINING (offline, ~3-5 minutes on a laptop CPU)
  python orchestrator/rl_agent.py train --steps 80000 --out models/ppo_ecoedge.zip

RUN - LIVE INFERENCE
  python orchestrator/rl_agent.py serve --broker localhost --model models/ppo_ecoedge.zip

RUN - BASELINE
  python orchestrator/rl_agent.py serve --policy static_local
  python orchestrator/rl_agent.py serve --policy cloud_only
  python orchestrator/rl_agent.py serve --policy naive_buffer
"""

from __future__ import annotations
import argparse
import json
import logging
import os
import signal
import sys
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple

import numpy as np
import paho.mqtt.client as mqtt

import gymnasium as gym
from gymnasium import spaces


def _lazy_sb3():
    from stable_baselines3 import PPO
    from stable_baselines3.common.env_util import make_vec_env
    return PPO, make_vec_env


logging.basicConfig(level=logging.INFO,
    format="%(asctime)s [orch] %(levelname)s %(message)s",
    datefmt="%H:%M:%S")
log = logging.getLogger("orch")


ACTIONS: Tuple[str, ...] = (
    "local_full", "local_quant", "offload_peer", "buffer", "defer_cloud",
)
N_ACTIONS = len(ACTIONS)

FEATURE_NAMES = (
    "battery", "rssi_norm", "queue", "temp_var", "loss_rate",
)
N_FEATURES = len(FEATURE_NAMES)

ENERGY_MJ = {
    "local_full":   180.0, "local_quant":  90.0, "offload_peer": 140.0,
    "buffer":        20.0, "defer_cloud":  60.0,
}
LATENCY_MS = {
    "local_full":   800, "local_quant":   400, "offload_peer": 600,
    "buffer":         50, "defer_cloud":  1500,
}

W_ENERGY      = 0.01
W_LATENCY     = 0.001
W_ACCURACY    = 5.0
W_COMPLETION  = 3.0
W_DROP        = 10.0


class EcoEdgeEnv(gym.Env):
    """Single-node decision env for PPO training and evaluation."""
    metadata = {"render_modes": []}

    def __init__(self, max_steps: int = 200, seed: Optional[int] = None):
        super().__init__()
        self.action_space      = spaces.Discrete(N_ACTIONS)
        self.observation_space = spaces.Box(0.0, 1.0,
                                            shape=(N_FEATURES,),
                                            dtype=np.float32)
        self.max_steps = max_steps
        self._rng = np.random.default_rng(seed)
        self.reset(seed=seed)

    def reset(self, *, seed: Optional[int] = None, options=None):
        if seed is not None:
            self._rng = np.random.default_rng(seed)
        self.t = 0
        self.battery   = float(self._rng.uniform(0.3, 1.0))
        self.rssi_norm = float(self._rng.uniform(0.2, 0.95))
        self.queue     = 0.0
        self.temp_var  = float(self._rng.uniform(0.0, 0.3))
        self.loss_rate = float(self._rng.uniform(0.0, 0.5))
        return self._obs(), {}

    def _obs(self) -> np.ndarray:
        return np.array([self.battery, self.rssi_norm, self.queue,
                         self.temp_var, self.loss_rate], dtype=np.float32)

    def step(self, action: int):
        assert self.action_space.contains(action)
        a_name = ACTIONS[int(action)]

        energy  = ENERGY_MJ[a_name]
        latency = LATENCY_MS[a_name]

        if a_name == "buffer":
            completed = 1 if self.queue < 0.95 else 0
            self.queue = min(1.0, self.queue + 0.05)
            accurate = 0
        elif a_name == "defer_cloud":
            completed = 1 if self._rng.random() > self.loss_rate * 0.5 else 0
            accurate  = completed
        elif a_name == "offload_peer":
            ok = self._rng.random() > self.loss_rate
            completed = 1 if ok else 0
            accurate  = completed
        elif a_name == "local_quant":
            completed = 1
            accurate  = 1 if self._rng.random() > 0.10 else 0
        else:
            completed = 1
            accurate  = 1 if self._rng.random() > 0.03 else 0

        dropped = 1 if (a_name == "offload_peer" and not completed) else 0

        drain_pct = {"local_full":0.005, "local_quant":0.0025,
                     "offload_peer":0.004, "buffer":0.0005,
                     "defer_cloud":0.002}[a_name]
        self.battery = max(0.0, self.battery - drain_pct)
        if self.battery <= 0.05:
            completed, accurate = 0, 0

        if a_name != "buffer":
            self.queue = max(0.0, self.queue - 0.02)

        self.rssi_norm = float(np.clip(
            self.rssi_norm + self._rng.normal(0, 0.02), 0.0, 1.0))
        self.loss_rate = float(np.clip(
            self.loss_rate + self._rng.normal(0, 0.03), 0.0, 0.95))
        self.temp_var  = float(np.clip(
            self.temp_var + self._rng.normal(0, 0.02), 0.0, 1.0))

        reward = (
            - W_ENERGY     * energy
            - W_LATENCY    * latency
            + W_ACCURACY   * accurate
            + W_COMPLETION * completed
            - W_DROP       * dropped
        )

        self.t += 1
        terminated = self.battery <= 0.0
        truncated  = self.t >= self.max_steps
        info = {"action": a_name, "completed": completed, "accurate": accurate,
                "energy": energy, "latency": latency}
        return self._obs(), float(reward), terminated, truncated, info


def policy_static_local(obs):  return 0
def policy_cloud_only(obs):    return 4
def policy_naive_buffer(obs):
    return 3 if obs[1] < 0.4 else 0

BASELINE_POLICIES = {
    "static_local":  policy_static_local,
    "cloud_only":    policy_cloud_only,
    "naive_buffer":  policy_naive_buffer,
}


def train(args):
    PPO, make_vec_env = _lazy_sb3()
    env = make_vec_env(lambda: EcoEdgeEnv(seed=args.seed), n_envs=4)
    log.info("Training PPO for %d timesteps...", args.steps)
    model = PPO(
        "MlpPolicy", env, verbose=1, seed=args.seed,
        learning_rate=3e-4, n_steps=512, batch_size=128, gamma=0.95,
        ent_coef=0.01, policy_kwargs=dict(net_arch=[64, 64]),
    )
    model.learn(total_timesteps=args.steps)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    model.save(args.out)
    log.info("Saved %s", args.out)

    eval_env = EcoEdgeEnv(seed=args.seed + 1)
    rews = []
    for _ in range(20):
        obs, _ = eval_env.reset()
        ep_r = 0.0; done = False
        while not done:
            a, _ = model.predict(obs, deterministic=True)
            obs, r, term, trunc, _ = eval_env.step(int(a))
            ep_r += r; done = term or trunc
        rews.append(ep_r)
    log.info("Eval: mean=%.2f  std=%.2f  min=%.2f  max=%.2f",
             float(np.mean(rews)), float(np.std(rews)),
             float(np.min(rews)),  float(np.max(rews)))


@dataclass
class LiveNodeState:
    samples: Deque[dict] = field(default_factory=lambda: deque(maxlen=10))
    sent: int     = 0
    lost: int     = 0
    queued: int   = 0
    last_battery: float = 100.0
    is_sim: bool  = False
    last_action_ts: float = 0.0


class OrchestratorService:
    def __init__(self, args):
        self.args = args
        self.nodes: Dict[str, LiveNodeState] = defaultdict(LiveNodeState)
        # unique ID per run so concurrent/sequential runs never kick each other
        client_id = f"orchestrator-{args.policy}-{int(time.time())}"
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=client_id)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.stop_evt = threading.Event()

        self.decisions: List[dict] = []
        self.results:   List[dict] = []
        self.csv_path = args.log_csv

        self.model = None
        self.baseline_fn = None
        if args.policy in BASELINE_POLICIES:
            self.baseline_fn = BASELINE_POLICIES[args.policy]
            log.info("Using BASELINE policy: %s", args.policy)
        else:
            from stable_baselines3 import PPO
            if not os.path.isfile(args.model):
                log.error("Model not found: %s - run `train` first.", args.model)
                sys.exit(2)
            self.model = PPO.load(args.model)
            log.info("Loaded PPO model: %s", args.model)

    def _on_connect(self, c, u, f, rc, props=None):
        log.info("MQTT connected rc=%s", rc)
        c.subscribe("ecoedge/node/+/telemetry", qos=1)
        c.subscribe("ecoedge/sim/+/telemetry",  qos=1)
        c.subscribe("ecoedge/node/+/status",    qos=0)
        c.subscribe("ecoedge/sim/+/status",     qos=0)
        c.subscribe("ecoedge/orchestrator/result", qos=1)
        c.subscribe("ecoedge/experiment/control",  qos=1)

    def _on_message(self, c, u, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except Exception:
            return
        topic = msg.topic
        if topic.endswith("/telemetry"):
            self._on_telemetry(topic, payload)
        elif topic.endswith("/status"):
            self._on_status(payload)
        elif topic == "ecoedge/orchestrator/result":
            self._on_result(payload)
        elif topic == "ecoedge/experiment/control":
            self._on_control(payload)

    def _on_status(self, d: dict):
        nid = d.get("node")
        if not nid: return
        st = self.nodes[nid]
        if "battery" in d: st.last_battery = float(d["battery"])
        if "queued"  in d: st.queued       = int(d["queued"])

    def _on_result(self, d: dict):
        self.results.append(d)
        if not d.get("ok", True):
            nid = d.get("node")
            if nid in self.nodes:
                self.nodes[nid].lost += 1

    def _on_control(self, d: dict):
        if d.get("type") == "outage":
            log.warning("control: outage broadcast received: %s", d)
            self.client.publish("ecoedge/experiment/control",
                                json.dumps(d), qos=1)

    def _on_telemetry(self, topic: str, d: dict):
        nid = d.get("node")
        if not nid: return
        st = self.nodes[nid]
        st.samples.append(d)
        st.sent += 1
        st.is_sim = topic.startswith("ecoedge/sim/")

        feats = self._featurize(st, d)
        action_idx = self._choose(feats)
        action     = ACTIONS[action_idx]

        ns = "sim" if st.is_sim else "node"
        self.client.publish(f"ecoedge/{ns}/{nid}/cmd",
                            json.dumps({"action": action,
                                        "deadline_ms": 1500}), qos=1)

        rec = {
            "ts":       int(time.time() * 1000),
            "node":     nid,
            "action":   action,
            "features": feats.tolist(),
            "policy":   (self.args.policy
                         if self.args.policy in BASELINE_POLICIES
                         else "ppo"),
        }
        self.decisions.append(rec)
        self.client.publish("ecoedge/orchestrator/decision",
                            json.dumps(rec), qos=0)

        st.last_action_ts = time.time()

        if len(self.decisions) % 20 == 0:
            self._flush_csv()
            log.info("decisions=%d  recent action dist=%s",
                     len(self.decisions),
                     self._recent_dist(100))

    def _featurize(self, st: LiveNodeState, d: dict) -> np.ndarray:
        battery = (st.last_battery / 100.0 if st.is_sim else 1.0)

        rssi   = d.get("rssi", -70)
        rssi_n = float(np.clip((rssi + 100) / 50.0, 0.0, 1.0))

        queue_n = float(np.clip(st.queued / 20.0, 0.0, 1.0))

        temps = [s.get("temp", 25.0) for s in st.samples]
        var_n = float(np.clip(np.var(temps) / 10.0 if len(temps) > 1 else 0.0,
                              0.0, 1.0))

        loss_n = float(st.lost / max(st.sent, 1))

        return np.array([battery, rssi_n, queue_n, var_n, loss_n],
                        dtype=np.float32)

    def _choose(self, feats: np.ndarray) -> int:
        if self.baseline_fn is not None:
            return int(self.baseline_fn(feats))
        a, _ = self.model.predict(feats, deterministic=False)
        return int(a)

    def _recent_dist(self, n: int) -> dict:
        recent = self.decisions[-n:]
        out = {a: 0 for a in ACTIONS}
        for r in recent:
            out[r["action"]] = out.get(r["action"], 0) + 1
        return out

    def _flush_csv(self):
        try:
            import pandas as pd
            os.makedirs(os.path.dirname(self.csv_path) or ".", exist_ok=True)
            pd.DataFrame(self.decisions).to_csv(self.csv_path, index=False)
        except Exception:
            log.exception("CSV flush failed")

    def _flush_loop(self):
        """Write CSV every 10 s so a forceful kill never loses more than 10 s of data."""
        while not self.stop_evt.wait(10):
            self._flush_csv()

    def start(self):
        self.client.connect(self.args.broker, self.args.port, keepalive=60)
        self.client.loop_start()          # background thread — safe to publish inside callbacks
        threading.Thread(target=self._flush_loop, daemon=True).start()
        self.stop_evt.wait()              # block until stop() is called

    def stop(self):
        self.stop_evt.set()
        self._flush_csv()
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception: pass


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="EcoEdge-SLM RL orchestrator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("train",  help="train PPO offline on EcoEdgeEnv")
    t.add_argument("--steps", default=80000, type=int)
    t.add_argument("--seed",  default=42, type=int)
    t.add_argument("--out",   default="models/ppo_ecoedge.zip")

    s = sub.add_parser("serve", help="run live inference against MQTT")
    s.add_argument("--broker", default=os.environ.get("ECOEDGE_BROKER", "localhost"))
    s.add_argument("--port",   default=1883, type=int)
    s.add_argument("--model",  default="models/ppo_ecoedge.zip")
    s.add_argument("--policy", default="ppo",
                   choices=["ppo", *BASELINE_POLICIES.keys()])
    s.add_argument("--log-csv", default="logs/decisions.csv")
    return ap.parse_args()


def main():
    args = parse_args()
    if args.cmd == "train":
        train(args); return

    svc = OrchestratorService(args)
    def _sig(_s, _f):
        log.info("stopping orchestrator")
        svc.stop(); sys.exit(0)
    signal.signal(signal.SIGINT,  _sig)
    signal.signal(signal.SIGTERM, _sig)
    svc.start()


if __name__ == "__main__":
    main()
