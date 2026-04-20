#!/usr/bin/env python3
"""
EcoEdge-SLM - PHASE 6 - Streamlit Live Dashboard
Runs on: Laptop. Open http://localhost:8501 after `streamlit run ...`

RUN
  streamlit run dashboard/app.py -- --broker localhost
"""

from __future__ import annotations
import argparse
import json
import os
import sys
import threading
import time
from collections import defaultdict, deque

import pandas as pd
import streamlit as st
import paho.mqtt.client as mqtt


def get_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker", default=os.environ.get("ECOEDGE_BROKER", "localhost"))
    ap.add_argument("--port",   default=1883, type=int)
    ap.add_argument("--logs",   default="logs")
    return ap.parse_known_args(sys.argv[1:])[0]

ARGS = get_args()

st.set_page_config(page_title="EcoEdge-SLM", layout="wide",
                   initial_sidebar_state="expanded")


# ---------------------------------------------------------------------------
# True singleton: @st.cache_resource is called exactly once per process,
# survives Streamlit reruns and multiple browser tabs. The MQTT thread is
# started inside it, so exactly one listener exists for the dashboard's
# lifetime.
# ---------------------------------------------------------------------------
@st.cache_resource
def get_mqtt_state():
    state = {
        "telem":     defaultdict(lambda: deque(maxlen=200)),
        "status":    {},
        "decisions": deque(maxlen=2000),
        "advice":    {},
        "results":   deque(maxlen=2000),
        "lock":      threading.Lock(),
        "conn":      {"rc": None, "msgs": 0, "last_topic": None,
                      "last_ts": 0, "errors": []},
    }

    def on_connect(c, u, f, rc, props=None):
        state["conn"]["rc"] = rc
        c.subscribe("ecoedge/#", qos=0)

    def on_message(c, u, msg):
        with state["lock"]:
            state["conn"]["msgs"]       += 1
            state["conn"]["last_topic"]  = msg.topic
            state["conn"]["last_ts"]     = time.time()
        try:
            d = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except Exception:
            return
        t = msg.topic
        with state["lock"]:
            if t.endswith("/telemetry"):
                nid = d.get("node")
                if nid:
                    state["telem"][nid].append(d)
            elif t.endswith("/status"):
                nid = d.get("node")
                if nid:
                    state["status"][nid] = d
            elif t == "ecoedge/orchestrator/decision":
                state["decisions"].append(d)
            elif t == "ecoedge/orchestrator/result":
                state["results"].append(d)
            elif t == "ecoedge/pi/advice":
                nid = d.get("node")
                if nid:
                    state["advice"][nid] = d

    def runner():
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                        client_id=f"dashboard-{int(time.time())}")
        c.on_connect = on_connect
        c.on_message = on_message
        while True:
            try:
                c.connect(ARGS.broker, ARGS.port, 60)
                c.loop_forever()
            except Exception as e:
                state["conn"]["errors"].append(str(e))
                state["conn"]["errors"] = state["conn"]["errors"][-5:]
                time.sleep(2)

    threading.Thread(target=runner, daemon=True, name="dash-mqtt").start()
    return state


STATE = get_mqtt_state()


@st.cache_resource
def control_client():
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="dash-ctl")
    c.connect(ARGS.broker, ARGS.port, 60)
    c.loop_start()
    return c


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
st.sidebar.title("EcoEdge-SLM Controls")
st.sidebar.caption(f"Broker: `{ARGS.broker}:{ARGS.port}`")

conn = STATE["conn"]
rc   = conn["rc"]
if rc == 0:
    st.sidebar.success(f"MQTT OK - {conn['msgs']} msgs")
elif rc is None:
    st.sidebar.warning("MQTT connecting...")
else:
    st.sidebar.error(f"MQTT rc={rc}")
if conn["last_topic"]:
    ago = time.time() - conn["last_ts"]
    st.sidebar.caption(f"last: `{conn['last_topic']}` ({ago:.0f}s ago)")
if conn["errors"]:
    st.sidebar.caption(f"err: {conn['errors'][-1]}")

st.sidebar.subheader("Network outage simulator")
col_a, col_b = st.sidebar.columns(2)
if col_a.button("30 s @ 50%"):
    control_client().publish("ecoedge/experiment/control",
        json.dumps({"type":"outage", "duration_s":30, "loss_rate":0.5}), qos=1)
    st.sidebar.success("outage 30s/50% sent")
if col_b.button("60 s @ 100%"):
    control_client().publish("ecoedge/experiment/control",
        json.dumps({"type":"outage", "duration_s":60, "loss_rate":1.0}), qos=1)
    st.sidebar.success("outage 60s/100% sent")

st.sidebar.subheader("Baseline switcher")
st.sidebar.selectbox(
    "Active policy (run separately)", ["ppo", "static_local", "cloud_only", "naive_buffer"])
st.sidebar.caption("Restart `rl_agent.py serve --policy <x>` to apply.")

st.sidebar.subheader("Refresh")
refresh_s = st.sidebar.slider("Auto-refresh (seconds)", 1, 10, 3)


# ---------------------------------------------------------------------------
st.title("EcoEdge-SLM Live Dashboard")
st.caption("Hybrid edge-AI orchestrator - 2 real ESP32 + 8 sim nodes + Pi SLM")

with STATE["lock"]:
    telem_snap     = {k: list(v) for k, v in STATE["telem"].items()}
    status_snap    = dict(STATE["status"])
    decisions_snap = list(STATE["decisions"])
    results_snap   = list(STATE["results"])
    advice_snap    = dict(STATE["advice"])


# Fleet status
st.subheader("Fleet status")
all_nodes = sorted(telem_snap.keys())
if not all_nodes:
    st.info(f"Waiting for MQTT messages... (msgs seen: {conn['msgs']}, "
            f"last topic: {conn['last_topic']}, rc: {rc})")
else:
    cols = st.columns(5)
    now_ms = int(time.time() * 1000)
    for i, nid in enumerate(all_nodes[:10]):
        with cols[i % 5]:
            last = telem_snap[nid][-1] if telem_snap[nid] else {}
            ago  = (now_ms - last.get("ts", 0)) / 1000.0 if last else 9999
            color = "OK" if ago < 90 else ("WARN" if ago < 300 else "DOWN")
            st.metric(
                label=f"[{color}] {nid}",
                value=f"{last.get('temp', '--')} C",
                delta=f"hum {last.get('hum','--')}%   rssi {last.get('rssi','--')}",
            )
            stt = status_snap.get(nid, {})
            if stt:
                bat = stt.get("battery", 100)
                qd  = stt.get("queued",  0)
                st.caption(f"bat {bat}%   q={qd}   "
                           f"{'OUTAGE' if stt.get('outage') else ''}")


# Live temperature chart
st.subheader("Live temperature (last 50 samples / node)")
rows = []
for nid, dq in telem_snap.items():
    for d in dq[-50:]:
        rows.append({"node": nid, "ts": d.get("ts"), "temp": d.get("temp")})
if rows:
    df = pd.DataFrame(rows)
    pivot = df.pivot_table(index="ts", columns="node", values="temp")
    st.line_chart(pivot, height=260)


# Orchestrator action distribution
st.subheader("Orchestrator action distribution (last 5 min)")
if decisions_snap:
    dd = pd.DataFrame(decisions_snap)
    cutoff = int(time.time() * 1000) - 5 * 60 * 1000
    recent = dd[dd["ts"] > cutoff]
    if len(recent):
        col1, col2 = st.columns([2, 1])
        with col1:
            st.bar_chart(recent["action"].value_counts())
        with col2:
            st.dataframe(recent.tail(8)[["ts","node","action"]],
                         hide_index=True, use_container_width=True)
    else:
        st.info("No decisions in the last 5 minutes.")
else:
    st.info("Orchestrator has not published any decisions yet.")


# Cumulative energy by policy
st.subheader("Cumulative energy by policy")
ENERGY_LOOKUP = {
    "local_full":180,"local_quant":90,"offload_peer":140,
    "buffer":20,"defer_cloud":60,
}
file_map = {
    "PPO (ours)":   os.path.join(ARGS.logs, "decisions_ppo.csv"),
    "Static-Local": os.path.join(ARGS.logs, "decisions_static_local.csv"),
    "Cloud-Only":   os.path.join(ARGS.logs, "decisions_cloud_only.csv"),
    "Naive-Buffer": os.path.join(ARGS.logs, "decisions_naive_buffer.csv"),
}
dfs = []
for label, path in file_map.items():
    if os.path.isfile(path):
        try:
            x = pd.read_csv(path)
            x["energy_mj"]     = x["action"].map(ENERGY_LOOKUP).fillna(100)
            x["cum_energy_mj"] = x["energy_mj"].cumsum()
            x["policy"]        = label
            x["decision"]      = range(len(x))
            dfs.append(x[["decision","cum_energy_mj","policy"]])
        except Exception as e:
            st.caption(f"Could not parse {path}: {e}")
if dfs:
    big   = pd.concat(dfs)
    pivot = big.pivot_table(index="decision", columns="policy", values="cum_energy_mj")
    st.line_chart(pivot, height=260)
else:
    st.info("Run baselines (`rl_agent.py serve --policy <x>`) and rename the "
            "produced `logs/decisions.csv` to `logs/decisions_<policy>.csv`.")


# Pi advice
st.subheader("Latest irrigation advice (Pi - SmolLM2-135M)")
if advice_snap:
    for nid, d in list(advice_snap.items())[-6:]:
        st.info(f"**{nid}** - {d.get('advice','-')}  "
                f"_(t_avg={d.get('avg_t')}C  h_avg={d.get('avg_h')}%  "
                f"lat={d.get('latency_s','?')}s)_")
else:
    st.info("Pi has not published any advice yet.")


st.caption(f"Last refresh: {time.strftime('%H:%M:%S')}  "
           f"-  decisions={len(decisions_snap)}  "
           f"results={len(results_snap)}  "
           f"mqtt_msgs={conn['msgs']}")

time.sleep(refresh_s)
st.rerun()
