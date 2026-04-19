#!/usr/bin/env python3
"""Aggregate logs/decisions_*.csv into a single comparison table + plots."""
import glob
import os

import matplotlib.pyplot as plt
import pandas as pd

ENERGY  = {"local_full": 180, "local_quant": 90, "offload_peer": 140,
           "buffer": 20, "defer_cloud": 60}
LATENCY = {"local_full": 800, "local_quant": 400, "offload_peer": 600,
           "buffer": 50, "defer_cloud": 1500}
COMPL   = {"local_full": 1, "local_quant": 1, "offload_peer": 1,
           "buffer": 0, "defer_cloud": 1}


def main():
    rows = []
    for f in sorted(glob.glob("logs/decisions_*.csv")):
        pol = os.path.basename(f).replace("decisions_", "").replace(".csv", "")
        df  = pd.read_csv(f)
        if df.empty:
            continue
        df["energy"]    = df["action"].map(ENERGY)
        df["latency"]   = df["action"].map(LATENCY)
        df["completed"] = df["action"].map(COMPL)
        rows.append({
            "policy":              pol,
            "decisions":           len(df),
            "total_energy_J":      round(df["energy"].sum() / 1000.0, 2),
            "mean_latency_ms":     round(df["latency"].mean(), 1),
            "completion_rate":     round(df["completed"].mean(), 3),
            "energy_per_task_mJ":  round(df["energy"].mean(), 1),
        })

    if not rows:
        print("No logs/decisions_*.csv files found. Run baselines.py first.")
        return

    table = pd.DataFrame(rows).sort_values("policy")
    print("\n=== Policy comparison ===")
    print(table.to_string(index=False))
    os.makedirs("logs", exist_ok=True)
    table.to_csv("logs/comparison.csv", index=False)

    ax = table.plot.bar(x="policy", y="energy_per_task_mJ", legend=False)
    ax.set_ylabel("Energy / task (mJ)")
    ax.set_title("EcoEdge-SLM - energy per task")
    plt.tight_layout()
    plt.savefig("logs/energy_per_task.png")
    print("-> logs/energy_per_task.png")
    plt.close()

    ax = table.plot.bar(x="policy", y="completion_rate", legend=False, color="seagreen")
    ax.set_ylabel("Task completion rate")
    ax.set_ylim(0, 1)
    plt.tight_layout()
    plt.savefig("logs/completion_rate.png")
    print("-> logs/completion_rate.png")
    plt.close()


if __name__ == "__main__":
    main()
