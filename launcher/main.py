#!/usr/bin/env python3
"""
EcoEdge-SLM - PHASE 7 - Main Launcher
Starts: bridge + orchestrator + dashboard (+ optional SSH tail of Pi logs).

USAGE
  python launcher/main.py
  python launcher/main.py --no-dashboard
  python launcher/main.py --policy static_local
  python launcher/main.py --pi-host pi@ecoedge-pi.local
"""

from __future__ import annotations
import argparse
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import List, Optional

PYTHON = sys.executable
ROOT   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cmd_bridge(args):
    return [PYTHON, os.path.join(ROOT, "sim", "edgesim_bridge.py"),
            "--broker", args.broker, "--num", str(args.sim_nodes),
            "--seed", str(args.seed)]


def cmd_orchestrator(args):
    base = [PYTHON, os.path.join(ROOT, "orchestrator", "rl_agent.py"),
            "serve", "--broker", args.broker,
            "--policy", args.policy,
            "--log-csv", os.path.join(ROOT, "logs",
                                      f"decisions_{args.policy}.csv")]
    if args.policy == "ppo":
        base += ["--model", args.model]
    return base


def cmd_dashboard(args):
    return ["streamlit", "run",
            os.path.join(ROOT, "dashboard", "app.py"),
            "--server.port", str(args.dash_port),
            "--", "--broker", args.broker]


def cmd_pi_tail(args):
    return ["ssh", args.pi_host,
            "tail -F ~/ecoedge_logs/pi_slm.log 2>/dev/null || "
            "echo '(pi log not found - run pi/slm_inference.py with stdout redirect)'"]


class TaggedProc:
    """Subprocess whose stdout/stderr is line-prefixed and pumped to ours."""
    def __init__(self, name: str, cmd: List[str]):
        self.name = name
        self.cmd  = cmd
        self.proc: Optional[subprocess.Popen] = None
        self.threads: List[threading.Thread] = []

    def start(self):
        print(f"[launcher] starting {self.name}: {' '.join(self.cmd)}")
        kwargs = dict(
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, cwd=ROOT,
        )
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        self.proc = subprocess.Popen(self.cmd, **kwargs)
        t = threading.Thread(target=self._pump, daemon=True)
        t.start()
        self.threads.append(t)

    def _pump(self):
        try:
            for line in self.proc.stdout:
                sys.stdout.write(f"[{self.name}] {line}")
                sys.stdout.flush()
        except Exception:
            pass

    def stop(self):
        if not self.proc: return
        try:
            if os.name == "nt":
                self.proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try: self.proc.kill()
            except Exception: pass


def check_broker(host: str, port: int) -> bool:
    import socket
    s = socket.socket()
    s.settimeout(2.0)
    try:
        s.connect((host, port))
        s.close()
        return True
    except Exception:
        return False


def preflight(args) -> bool:
    ok = True
    if not check_broker(args.broker, 1883):
        print(f"[launcher] FAIL: no MQTT broker on {args.broker}:1883.")
        print("           Start Mosquitto first (PHASE 1 section 1.4).")
        ok = False
    if args.policy == "ppo" and not os.path.isfile(args.model):
        print(f"[launcher] FAIL: PPO model missing: {args.model}")
        print("           Run: python orchestrator/rl_agent.py train")
        ok = False
    if not args.no_dashboard and shutil.which("streamlit") is None:
        print("[launcher] FAIL: streamlit not on PATH. pip install streamlit")
        ok = False
    return ok


def parse_args():
    ap = argparse.ArgumentParser(description="EcoEdge-SLM unified launcher")
    ap.add_argument("--broker",        default="localhost")
    ap.add_argument("--sim-nodes",     default=8, type=int)
    ap.add_argument("--seed",          default=42, type=int)
    ap.add_argument("--policy",        default="ppo",
                    choices=["ppo","static_local","cloud_only","naive_buffer"])
    ap.add_argument("--model",         default=os.path.join(ROOT, "models",
                                                            "ppo_ecoedge.zip"))
    ap.add_argument("--dash-port",     default=8501, type=int)
    ap.add_argument("--no-dashboard",  action="store_true")
    ap.add_argument("--no-bridge",     action="store_true")
    ap.add_argument("--pi-host",       default=None,
                    help="e.g. pi@ecoedge-pi.local - tail Pi logs over SSH")
    return ap.parse_args()


def main():
    args = parse_args()
    print("=" * 64)
    print("  EcoEdge-SLM Launcher")
    print(f"  broker={args.broker}  sim_nodes={args.sim_nodes}  policy={args.policy}")
    print("=" * 64)

    if not preflight(args):
        sys.exit(2)

    procs: List[TaggedProc] = []

    if not args.no_bridge:
        procs.append(TaggedProc("bridge",       cmd_bridge(args)))
    procs.append(TaggedProc("orchestrator", cmd_orchestrator(args)))
    if not args.no_dashboard:
        procs.append(TaggedProc("dashboard",    cmd_dashboard(args)))
    if args.pi_host:
        procs.append(TaggedProc("pi-log",       cmd_pi_tail(args)))

    for p in procs:
        p.start()
        time.sleep(1.5)

    print("\n[launcher] stack up. Dashboard: "
          f"http://localhost:{args.dash_port}")
    print("[launcher] Ctrl+C to stop everything.\n")

    def shutdown(*_):
        print("\n[launcher] shutting down...")
        for p in reversed(procs):
            p.stop()
        sys.exit(0)
    signal.signal(signal.SIGINT,  shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    while True:
        time.sleep(5)
        for p in procs:
            if p.proc and p.proc.poll() is not None:
                print(f"[launcher] {p.name} exited (rc={p.proc.returncode}); "
                      "restarting in 3s")
                time.sleep(3)
                p.start()


if __name__ == "__main__":
    main()
