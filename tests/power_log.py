#!/usr/bin/env python3
"""
Log current draw of an ESP32 node running a specific action.

Two modes:
  --serial COMx          stream mA at 1Hz from a meter that exposes UART
  --manual               prompts you to enter readings every 10s
Produces logs/power_<action>.csv with columns ts, mA, V, mW.
"""
import argparse
import csv
import os
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", required=True,
                    choices=["local_full", "local_quant", "offload_peer",
                             "buffer", "defer_cloud", "idle"])
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--manual",  action="store_true")
    ap.add_argument("--serial",  default=None,
                    help="serial port for KWS-style meter, e.g. COM7 or /dev/ttyUSB1")
    a = ap.parse_args()
    out = os.path.join("logs", f"power_{a.action}.csv")
    os.makedirs("logs", exist_ok=True)

    rows = []
    t0 = time.time()
    print(f"Logging {a.action} for {a.seconds}s -> {out}")

    if a.serial:
        import serial  # pip install pyserial
        s = serial.Serial(a.serial, 9600, timeout=1)
        while time.time() - t0 < a.seconds:
            line = s.readline().decode("ascii", errors="ignore").strip()
            try:
                parts = [float(x) for x in line.replace(",", " ").split()
                         if x.replace(".", "", 1).isdigit()]
                if len(parts) >= 2:
                    V, I_mA = parts[0], parts[1]
                    rows.append([round(time.time() - t0, 2), I_mA, V, V * I_mA])
            except Exception:
                continue
    else:
        next_t = 10
        while time.time() - t0 < a.seconds:
            time.sleep(max(0, next_t - (time.time() - t0)))
            v = input(f"  t={int(time.time()-t0):3d}s  enter mA: ").strip()
            try:
                ma = float(v)
            except Exception:
                continue
            rows.append([round(time.time() - t0, 2), ma, 5.0, 5.0 * ma])
            next_t += 10

    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "mA", "V", "mW"])
        w.writerows(rows)

    if rows:
        avg_mW = sum(r[3] for r in rows) / len(rows)
        joules = avg_mW / 1000.0 * a.seconds
        print(f"  avg={avg_mW:.1f} mW  -> {joules:.2f} J / {a.seconds}s")
        if a.seconds // 30:
            print(f"  ~= {(joules*1000)/(a.seconds//30):.1f} mJ / msg "
                  f"(assuming 30s ticks)")


if __name__ == "__main__":
    main()
