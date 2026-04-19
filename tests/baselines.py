#!/usr/bin/env python3
"""Run all 4 policies sequentially for N minutes each, save logs/decisions_<policy>.csv"""
import argparse
import os
import signal
import subprocess
import sys
import time

ROOT     = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY       = sys.executable
POLICIES = ["static_local", "cloud_only", "naive_buffer", "ppo"]


def run_one(policy: str, minutes: int, broker: str):
    out_csv = os.path.join(ROOT, "logs", f"decisions_{policy}.csv")
    if os.path.exists(out_csv):
        os.remove(out_csv)
    cmd = [PY, os.path.join(ROOT, "orchestrator", "rl_agent.py"), "serve",
           "--broker", broker, "--policy", policy, "--log-csv", out_csv]
    if policy == "ppo":
        cmd += ["--model", os.path.join(ROOT, "models", "ppo_ecoedge.zip")]
    print(f"\n=== {policy} for {minutes} min ===\n  {' '.join(cmd)}")

    kwargs = {"cwd": ROOT}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

    p = subprocess.Popen(cmd, **kwargs)
    try:
        time.sleep(minutes * 60)
    finally:
        try:
            if os.name == "nt":
                p.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                p.send_signal(signal.SIGINT)
            p.wait(timeout=10)
        except Exception:
            p.kill()
    size = os.path.getsize(out_csv) if os.path.exists(out_csv) else 0
    print(f"  -> {out_csv}  ({size} bytes)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=30)
    ap.add_argument("--broker",  default="localhost")
    ap.add_argument("--only",    nargs="*", default=POLICIES, choices=POLICIES)
    a = ap.parse_args()
    print("Make sure: bridge + (real ESP32s) are already running.")
    for pol in a.only:
        run_one(pol, a.minutes, a.broker)
    print("\nDone. Inspect logs/ and run analyze_results.py.")
