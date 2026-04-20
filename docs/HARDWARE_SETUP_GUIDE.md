# EcoEdge-SLM — The Complete End-to-End Guide

**From zero hardware knowledge to a live demo, including every problem we hit and how we solved it.**

> This guide is written so someone who has never touched an ESP32, Raspberry Pi, MQTT, or llama.cpp can still follow it. Every technical term is introduced the first time it appears. Every error we encountered during actual setup is documented with the fix.

---

## TABLE OF CONTENTS

1. [What is this project?](#part-0--what-is-this-project)
2. [Core concepts in plain English](#part-0b--core-concepts-in-plain-english)
3. [What you need](#part-0c--what-you-need)
4. [Circuit connections](#part-1--circuit-connections)
5. [Laptop preparation](#part-2--laptop-preparation)
6. [Flashing the ESP32 firmware](#part-3--flashing-the-esp32-firmware)
7. [Raspberry Pi setup (the hard part)](#part-4--raspberry-pi-setup)
8. [Running the full stack](#part-5--running-the-full-stack)
9. [Demo script](#part-6--demo-script-3-minutes)
10. **[Problems we hit and how we solved them](#part-7--problems-we-hit-and-how-we-solved-them)** ← important
11. [Generic troubleshooting](#part-8--generic-troubleshooting)
12. [Pre-demo checklist](#part-9--pre-demo-checklist)
13. [Quick reference commands](#part-10--quick-reference-commands)

---

## PART 0 — WHAT IS THIS PROJECT?

**EcoEdge-SLM** is a hybrid edge-AI system for smart farming. It decides — in real time — **where and how** each sensor reading should be processed to minimise energy while keeping the system working even during network outages.

Concretely, on a working demo:

- **2 real ESP32 microcontrollers** act as field sensor nodes (one with a real DHT11 temperature/humidity sensor, one running synthetic data to prove the system works even on sensor-less nodes).
- **8 simulated virtual nodes** running on the laptop represent a larger "farm" fleet.
- A **laptop** runs the central MQTT broker, the PPO reinforcement-learning orchestrator, and a live Streamlit dashboard.
- A **Raspberry Pi 4** runs a small language model (SmolLM2-135M) that produces irrigation advice in plain English.

When a sensor reading arrives, the PPO orchestrator picks one of 5 "actions":

| Action | Meaning | Energy cost |
|---|---|---|
| `local_full` | Run full inference on the node itself | 180 mJ |
| `local_quant` | Run quantized (compressed) inference on the node | 90 mJ |
| `offload_peer` | Send to another node that has spare capacity | 140 mJ |
| `buffer` | Store in ring buffer for later | 20 mJ |
| `defer_cloud` | Send to cloud queue | 60 mJ |

PPO learned that `local_quant` is optimal ~99 % of the time under clean conditions, and it automatically switches to `buffer` during network outages so no tasks are lost.

---

## PART 0B — CORE CONCEPTS IN PLAIN ENGLISH

If any of these terms are unfamiliar, read this section first.

### What is MQTT?
**MQTT** is a tiny messaging protocol designed for IoT devices. Think of it like a Slack workspace for machines: devices subscribe to channels (called **topics**) and publish short messages. A central **broker** (here: Mosquitto on the laptop) routes the messages. The ESP32s, the Pi, the simulator, and the dashboard all talk through the broker — no device ever talks to another directly.

Every message has a **topic**, e.g. `ecoedge/node/esp32-node-01/telemetry`. The `#` wildcard means "all topics under this prefix".

### What is an ESP32?
A ₹300 microcontroller with Wi-Fi built in. You write C++ code (we use the **Arduino framework** through **PlatformIO**), upload it over USB, and it runs forever — no operating system, no screen. It reads the DHT11 sensor, connects to Wi-Fi, and publishes readings to the MQTT broker.

### What is a DHT11?
A cheap digital sensor that reports ambient **temperature (°C)** and **humidity (%)**. The blue 3-pin breakout module already has the required pull-up resistor soldered on — you only need 3 jumper wires.

### What is PPO and reinforcement learning?
**PPO** (Proximal Policy Optimization) is a reinforcement-learning algorithm. During training (already done, saved as `models/ppo_ecoedge.zip`), it simulated millions of situations and learned a **policy**: a rule that maps "what I see" → "what action I should take". In production it just runs that policy — no learning happens at demo time.

### What is llama.cpp and GGUF?
**llama.cpp** is an open-source C++ program that can run large language models on very modest hardware, including a Raspberry Pi. It reads models in **GGUF** format — a compressed, single-file container for LLM weights. We use **SmolLM2-135M-Instruct**, a 135-million-parameter chat model, quantized to 4-bit (`Q4_K_M`) so the file is only ~105 MB and it fits the Pi's RAM.

### What is Streamlit?
A Python library that turns a script into a web dashboard. No HTML/CSS/JS required. Our dashboard subscribes to MQTT topics and renders live charts.

### Topology (who talks to whom)

```
          ┌───────────────────────── LAPTOP ─────────────────────────┐
          │                                                          │
ESP32-01 ─┼──► MQTT Broker ◄──► Sim Bridge ──► Orchestrator ──► CSV  │
          │    (Mosquitto)     (8 virtual nodes)     │               │
ESP32-02 ─┤         ▲                                ▼               │
          │         └──────── Streamlit Dashboard ◄──┘               │
          └──────────┬───────────────────────────────────────────────┘
                     │
                     │   (MQTT over Wi-Fi)
                     │
              ┌──────┴──────┐
              │ Raspberry   │
              │ Pi 4        │
              │ + llama.cpp │
              └─────────────┘
```

---

## PART 0C — WHAT YOU NEED

- Windows laptop with the repo at `E:\EcoEdge\ecoedge-slm\`
- 2× ESP32 DevKit V1 (38-pin, WROOM-32 chip)
- **1× DHT11 sensor module** (blue 3-pin PCB — NOT the bare 4-pin component)
- Raspberry Pi 4 (2 GB or 4 GB)
- MicroSD card (16 GB+, Class 10) **+ a card reader**
- 3× male-to-female jumper wires
- 1× USB-A → Micro-USB cable (used for each ESP32, one at a time)
- 1× USB-C power supply for the Pi (5 V / 3 A)
- All devices on the same Wi-Fi network *(strongly recommend the **Windows Mobile Hotspot** — read Part 7 for why)*

> **Single-sensor setup:** DHT11 goes on **node01** only. **Node02 stays unwired** — its firmware detects the missing sensor and generates realistic synthetic readings so the dashboard shows live data for both nodes.

---

## PART 1 — CIRCUIT CONNECTIONS

### 1.1 ESP32-node-01 — wire the DHT11 here

The DHT11 **module** (blue PCB, 3 pins) already has the pull-up resistor built in. Pin order as seen on the sensor side, left to right:

```
 DHT11 module                     ESP32 DevKit V1 (node01)
 ┌──────────────┐                 ┌────────────────────────────┐
 │ [S] Signal   │───Yellow────────►│ GPIO4  (D4)               │
 │ [+] VCC      │───Red───────────►│ 3V3    (NOT 5V!)          │
 │ [-] GND      │───Black─────────►│ GND                       │
 └──────────────┘                 └────────────────────────────┘
```

**Why 3.3 V, not 5 V?** ESP32 logic is 3.3 V. Powering the DHT11 at 5 V would send 5 V signals back into the ESP32 data pin and could damage it over time. DHT11 works perfectly at 3.3 V.

| DHT11 pin | Wire color | ESP32 pin |
|---|---|---|
| S (Signal) | Yellow | **GPIO4** |
| + (VCC) | Red | **3V3** |
| - (GND) | Black | **GND** |

### 1.2 ESP32-node-02 — no wiring

Leave node02 completely unwired on GPIO4. The firmware has a `SYNTHETIC_FALLBACK` mode: if `dht.readTemperature()` returns `NaN` (no sensor present), it generates slowly-drifting synthetic values so node02 still appears live on the dashboard. Serial will print:
```
[esp32-node-02] no sensor - synthetic T=26.1 H=58.4 act=0
```
**This is the intended, correct behaviour for node02.**

### 1.3 Pre-flight visual check

- node01: 3 jumpers on DHT11, nothing loose, no bare wire touching the board.
- node02: only the USB cable.

---

## PART 2 — LAPTOP PREPARATION

### 2.1 Find the laptop's IP (critical — wrong IP is the #1 cause of ESP32 "MQTT fail rc=-2")

Open PowerShell on the laptop:
```powershell
ipconfig
```

If you use the **Windows Mobile Hotspot** (recommended — see Part 7.3), look for:
```
Wireless LAN adapter Local Area Connection* 14:
   IPv4 Address. . . . . . . . . . . : 192.168.137.1
```
This `192.168.137.1` is **always** the gateway when using Windows Mobile Hotspot. That's your `MQTT_BROKER` address.

If you use a phone hotspot or home router instead, look under your normal Wi-Fi adapter and note the IPv4 (e.g. `192.168.0.103`). **But read Part 7.2 first — phone hotspots and many routers have "AP isolation" enabled which will block the ESP32 ↔ laptop traffic.**

### 2.2 Allow port 1883 through Windows Firewall

```powershell
New-NetFirewallRule -DisplayName "MQTT 1883" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
```

### 2.3 Verify the project

```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate

python -c "from orchestrator.rl_agent import EcoEdgeEnv; e=EcoEdgeEnv(); print('OK')"
# Expected: OK

dir models\ppo_ecoedge.zip
# Expected: shows the file ~200 KB
```

### 2.4 Start the Mosquitto broker

Open a dedicated PowerShell window (keep it open all session):
```powershell
Stop-Process -Name mosquitto -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2

& "C:\Program Files\Mosquitto\mosquitto.exe" -c E:\EcoEdge\ecoedge-slm\broker\ecoedge.conf -v
```

You should see:
```
mosquitto version 2.x.x starting
Opening ipv4 listen socket on port 1883
```

---

## PART 3 — FLASHING THE ESP32 FIRMWARE

### 3.1 Install USB-to-Serial drivers (do this FIRST)

When you plug in an ESP32, Windows Device Manager should show either:
- **Silicon Labs CP210x USB to UART Bridge** (most common), or
- **USB-SERIAL CH340** (cheaper clones)

If you see **"Code 28: drivers not installed"**, download:
- CP210x: https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers
- CH340: https://www.wch-ic.com/downloads/CH341SER_EXE.html

Install, reboot, re-check Device Manager. You should now see `COM3`, `COM4`, etc.

### 3.2 Install PlatformIO

```powershell
pip install platformio
```
Or use the **PlatformIO IDE** extension in VS Code (recommended — easier serial monitor).

### 3.3 Edit Wi-Fi credentials and broker IP

Open `E:\EcoEdge\ecoedge-slm\esp32\src\main.cpp`. Edit lines 21–23:

```cpp
static const char*    WIFI_SSID   = "abishek";           // your hotspot/router SSID
static const char*    WIFI_PASS   = "abisheka";          // your Wi-Fi password
static const char*    MQTT_BROKER = "192.168.137.1";     // laptop IP from Part 2.1
```

> `TELEMETRY_PERIOD_MS` is already `10000` (10 s) — good for demos. `SYNTHETIC_FALLBACK` is `1` — node02 gets synthetic data.

### 3.4 Flash node01

Plug in the first ESP32. Find its COM port in Device Manager.

```powershell
cd E:\EcoEdge\ecoedge-slm\esp32
pio run -e node01 -t upload --upload-port COM4
pio device monitor --port COM4 --baud 115200
```

Expected after ~10 s:
```
=== EcoEdge-SLM node esp32-node-01 booting ===
[esp32-node-01] WiFi OK 192.168.137.32 RSSI=-52
[esp32-node-01] MQTT connect... OK
[esp32-node-01] T=27.0 H=62.0 act=0
```

If `DHT NaN` on node01 → recheck GPIO4 wire.

### 3.5 Flash node02

Unplug node01, plug node02 (no DHT11). Find its COM port.
```powershell
pio run -e node02 -t upload --upload-port COM5
pio device monitor --port COM5 --baud 115200
```
Expected:
```
=== EcoEdge-SLM node esp32-node-02 booting ===
[esp32-node-02] WiFi OK 192.168.137.45 RSSI=-55
[esp32-node-02] MQTT connect... OK
[esp32-node-02] no sensor - synthetic T=26.1 H=58.4 act=0
```

### 3.6 Verify the ESP32s reach the broker

In the Mosquitto window you should see:
```
New client connected from 192.168.137.32 as esp32-node-01
New client connected from 192.168.137.45 as esp32-node-02
```

Live telemetry (new PowerShell window):
```powershell
& "C:\Program Files\Mosquitto\mosquitto_sub.exe" -t "ecoedge/node/#" -v
```
A JSON payload every 10 seconds per node.

---

## PART 4 — RASPBERRY PI SETUP

**This is the hardest part. Budget 60–90 minutes.** Read Part 7 (Problems we hit) alongside this section.

### 4.1 Pi OS + SSH

If your Pi already has Raspberry Pi OS installed, **skip re-imaging**. Just make sure SSH is enabled.

**If SSH was NOT enabled during install:**
- Attach a monitor + keyboard to the Pi, log in locally,
- `sudo raspi-config` → `Interface Options` → `SSH` → Enable → Reboot.

**If you need to re-image (no card reader alternative — use a friend's):**
1. Download **Raspberry Pi Imager**: https://www.raspberrypi.com/software/
2. Choose OS → Raspberry Pi OS Lite (64-bit).
3. Click the ⚙️ Advanced Options:
   - **Enable SSH** ✓
   - Username `pi`, password `ecoedge`
   - Configure Wi-Fi with your hotspot SSID/password
   - Hostname `ecoedge-pi`
4. Write, insert, boot.

### 4.2 Configure Wi-Fi on the Pi (if not done during imaging)

With monitor + keyboard:
```bash
sudo raspi-config
# → System Options → Wireless LAN → enter SSID and password
sudo reboot
```

Verify:
```bash
hostname -I   # should show 192.168.137.x if on Windows hotspot
```

### 4.3 SSH from laptop to Pi

```powershell
ssh pi@192.168.137.x
# password: ecoedge   (or whatever you set)
```

> **"Connection refused on port 22"** means SSH is NOT enabled on the Pi → use Part 4.1 method.

### 4.4 System dependencies

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-pip python3-venv git cmake build-essential libatomic1
```

### 4.5 Python venv

```bash
python3 -m venv ~/ecoedge_venv
source ~/ecoedge_venv/bin/activate
pip install paho-mqtt==2.1.0 numpy psutil
```

### 4.6 Copy the Pi inference script from laptop

On the **laptop**:
```powershell
scp E:\EcoEdge\ecoedge-slm\pi\slm_inference.py pi@192.168.137.x:~/slm_inference.py
```

### 4.7 Build llama.cpp on the Pi — with the atomic fix

> ⚠️ **This will fail at 98 % on stock Raspberry Pi OS GCC 10.2.1** with `undefined reference to '__atomic_fetch_add_8'`. Read Part 7.4 for the explanation. Apply the patch below **before** running cmake.

```bash
cd ~
git clone https://github.com/ggerganov/llama.cpp
cd llama.cpp

# PATCH: link libatomic into the ggml-base shared library
echo 'target_link_libraries(ggml-base PRIVATE atomic)' >> ggml/src/CMakeLists.txt

mkdir build && cd build
cmake .. -DCMAKE_BUILD_TYPE=Release -DLLAMA_BLAS=OFF
make -j2 llama-cli    # -j2 uses less RAM than -j4
```

Build takes ~15 min. You should end with `build/bin/llama-cli` existing.

### 4.8 Download SmolLM2 GGUF (use huggingface_hub, NOT wget)

> ⚠️ `wget` returns **401 Unauthorized** on some HF paths now. And `pip install huggingface_hub` without a version pin may hang building the Rust `hf-xet` wheel. Pin to 0.23.0. See Part 7.5.

```bash
source ~/ecoedge_venv/bin/activate
pip install "huggingface_hub==0.23.0"
mkdir -p ~/models

python3 - <<'PY'
from huggingface_hub import hf_hub_download
path = hf_hub_download(
    repo_id="bartowski/SmolLM2-135M-Instruct-GGUF",
    filename="SmolLM2-135M-Instruct-Q4_K_M.gguf",
    local_dir="/home/pi/models",
)
print("downloaded:", path)
PY
```

Verify:
```bash
ls -lh ~/models/SmolLM2-135M-Instruct-Q4_K_M.gguf
# ~105 MB
```

> **Filename is case-sensitive.** It's `SmolLM2-135M-Instruct-Q4_K_M.gguf` (capital S, L, M, Q, K, M). If you used a lowercase path anywhere, fix it with `sed`. See Part 7.7.

### 4.9 Smoke-test llama-cli

```bash
~/llama.cpp/build/bin/llama-cli \
  -m ~/models/SmolLM2-135M-Instruct-Q4_K_M.gguf \
  -p "Give one irrigation tip in 10 words:" \
  -n 20 --temp 0.3 < /dev/null
```

The `< /dev/null` closes stdin so the process exits after generating instead of hanging at the interactive `>` prompt. See Part 7.8 for why.

### 4.10 Start the Pi inference service

```bash
source ~/ecoedge_venv/bin/activate
python3 ~/slm_inference.py \
    --broker 192.168.137.1 \
    --model ~/models/SmolLM2-135M-Instruct-Q4_K_M.gguf \
    --llama ~/llama.cpp/build/bin/llama-cli \
    --llm-timeout 90
```

Expected:
```
[pi-slm] inference worker started (model=SmolLM2-135M-Instruct-Q4_K_M.gguf)
[pi-slm] MQTT connected rc=Success
[pi-slm] Pi inference service running.
[pi-slm] advice sim-node-00 (7.2s) -> Drip-irrigate at dawn; mulch to retain moisture.
```

---

## PART 5 — RUNNING THE FULL STACK

### 5.1 Four PowerShell windows on the laptop

**Window 1 — Mosquitto broker** (already running from Part 2.4).

**Window 2 — Simulation bridge (8 virtual nodes):**
```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
python sim\edgesim_bridge.py --broker localhost --num 8 --seed 42
```

**Window 3 — PPO orchestrator:**
```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
python orchestrator\rl_agent.py serve --broker localhost --policy ppo --model models\ppo_ecoedge.zip
```

**Window 4 — Streamlit dashboard:**
```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
streamlit run dashboard\app.py -- --broker localhost
```
Browser opens at http://localhost:8501.

### 5.2 One-command launcher

```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
python launcher\main.py --policy ppo
```

With Pi logs streamed into the same window:
```powershell
python launcher\main.py --policy ppo --pi-host pi@192.168.137.x
```

### 5.3 What the dashboard should show within ~30 s

- **Sidebar:** "MQTT OK - N msgs" (green). If it says "connecting" or shows `rc=-2`, see Part 7.1.
- **Fleet grid:** 8 sim nodes + 2 ESP32 real nodes all green.
- **Action distribution:** ~99 % `local_quant`.
- **Temperature chart:** live lines for every node.
- **Pi advice:** an entry for every 5 samples per node (so 1 per ~50 s per node).

---

## PART 6 — DEMO SCRIPT (3 MINUTES)

### 0:00–0:20 — Hook
> "Edge-AI systems on farms waste up to half their battery routing data to the wrong place. EcoEdge-SLM is a reinforcement-learning orchestrator running on ₹3,500 of real hardware that cuts energy 50 % while staying up through full network outages."

### 0:20–0:45 — Hardware tour
> "Two ESP32s — one with a real DHT11, one demonstrating sensor-less synthetic operation. A Raspberry Pi 4 running a 135 M-parameter language model quantized to 4-bit. The laptop is MQTT broker + PPO orchestrator. Total hardware: under ₹3,500."

### 0:45–1:15 — Architecture
*Open dashboard.*
> "All devices talk MQTT. Fleet: 2 real + 8 simulated nodes. Every 10 s, each node publishes a reading. PPO chooses one of 5 actions in milliseconds. It learned that `local_quant` is optimal — 50 % less energy than always running the full model."

### 1:15–2:00 — Live outage demo
*Click "30 s @ 50%" in the sidebar.*
> "50 % packet loss on the cloud path. Watch."
*Action distribution stays on `local_quant`. Node01 serial keeps ticking every 10 s.*
> "Cloud-only would lose half its tasks. PPO lost zero."

### 2:00–2:30 — Results
*Open `logs/energy_per_task.png` and `logs/comparison.csv`.*
> "Measured over 400 decisions per policy. PPO: **90 mJ/task, 404 ms**. Static-local: 180 mJ / 800 ms. Cloud-only under outage: **50 % failure rate**. PPO: **0 % failure**."

### 2:30–3:00 — Close
> "Entire stack is free and open source — Mosquitto, SimPy, Stable-Baselines3, llama.cpp, Streamlit. Model weights: 200 KB. Runs on a laptop CPU. No cloud APIs, no subscriptions. That's EcoEdge-SLM."

---

## PART 7 — PROBLEMS WE HIT AND HOW WE SOLVED THEM

> **Read this section even if nothing is broken yet.** Every bullet is a real issue we encountered during our setup. Knowing about them in advance will save you hours.

### 7.1 Dashboard shows "Waiting for MQTT messages" forever — even though broker has traffic

**What you see:** The Streamlit dashboard stays stuck on "Waiting for MQTT messages…" even though `mosquitto_sub -t "#"` on the laptop shows dozens of messages per second. Terminal shows repeated warnings:
```
Thread 'Thread-3 (mqtt_thread)': missing ScriptRunContext!
Thread 'Thread-4 (mqtt_thread)': missing ScriptRunContext!
Thread 'Thread-5 (mqtt_thread)': missing ScriptRunContext!
```

**Why this happens (beginner explanation):**
Streamlit re-runs the entire script from top to bottom every time anything changes (a button click, the auto-refresh timer, even a browser reload). Our original code stored state in `st.session_state`, which Streamlit resets **per browser tab**, and started an MQTT background thread each rerun. Result: a new thread was spawned every 3 seconds, each writing into a stale session-state object the UI was no longer reading. The "missing ScriptRunContext" warning says exactly that — the thread is orphaned from any active session.

**Fix:** Use Streamlit's `@st.cache_resource`. It's the officially supported singleton: Streamlit guarantees the decorated function runs **exactly once per process**, even across reruns and multiple browser tabs. We moved the shared state dict and the MQTT thread into a cached function (see [dashboard/app.py:42](../dashboard/app.py)). Now exactly one MQTT listener ever runs, and every rerun reads the same live data.

### 7.2 ESP32 says `MQTT fail rc=-2` (even though Wi-Fi is connected)

**What you see:**
```
[esp32-node-01] WiFi OK 192.168.0.107 RSSI=-54
[esp32-node-01] MQTT connect... fail rc=-2
```
and repeating. Port 1883 on the laptop is `LISTENING`. Firewall rule is added. The laptop IP is correct. Yet the ESP32 cannot reach the broker.

**Why (beginner explanation): AP isolation.**
Most consumer routers and phone hotspots have a security feature called **AP (Access Point) isolation** or **client isolation** enabled by default. It prevents devices on the same Wi-Fi network from talking to each other — they can only reach the internet. Great for coffee-shop Wi-Fi, fatal for our project, because the ESP32 needs to talk to the laptop **directly on the LAN**.

**How to diagnose:** From PowerShell on the laptop:
```powershell
ping 192.168.0.107     # (use the ESP32's reported IP)
```
If you see `Destination host unreachable` or 100 % loss despite both devices being on Wi-Fi → AP isolation is on.

**Fix — Windows Mobile Hotspot (cleanest):**
1. Windows → Settings → Network & Internet → **Mobile hotspot**.
2. Turn it ON. Set a name (SSID) and password.
3. Share your existing Wi-Fi or Ethernet.
4. Your laptop is now the AP itself, gateway `192.168.137.1`.
5. Put the Pi and both ESP32s on this hotspot. No AP isolation — all devices can reach `192.168.137.1`.
6. Set `MQTT_BROKER = "192.168.137.1"` in `main.cpp` and in Pi `--broker`.

This is why Part 2.1 and 4.10 use `192.168.137.1` throughout — it's the Windows Mobile Hotspot gateway and it's rock-solid.

### 7.3 ESP32 Code 28 — "The drivers for this device are not installed"

**Why:** Windows doesn't ship USB-to-serial drivers for CP210x / CH340 out of the box. Without them, the ESP32 does not get a COM port.

**Fix:**
- CP210x (Silicon Labs): https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers
- CH340 (WCH): https://www.wch-ic.com/downloads/CH341SER_EXE.html

Install → reboot → re-check Device Manager. A new `COMx` appears and `pio run -t upload` works.

### 7.4 llama.cpp build fails at 98 % on Pi — `undefined reference to '__atomic_fetch_add_8'`

**What you see:**
```
/usr/bin/ld: libggml-base.so: undefined reference to `__atomic_fetch_add_8'
collect2: error: ld returned 1 exit status
make: *** [Makefile] Error 2
```
after 14 minutes of successful compilation.

**Why (beginner explanation):**
Raspberry Pi 4 is a 64-bit ARM (ARMv8). For certain 8-byte atomic operations, the CPU needs runtime support from a library called **libatomic**. GCC 10.2.1 on stock Raspberry Pi OS generates calls to those runtime helpers but doesn't automatically link `libatomic`. It works for the `llama-cli` executable (because CMake links atomic there) but not for the `ggml-base` **shared library** (where CMake omits it).

**What didn't work:**
```bash
cmake .. -DCMAKE_EXE_LINKER_FLAGS="-latomic"          # only applies to exes
cmake .. -DBUILD_SHARED_LIBS=OFF                      # broke other modules
cmake .. -DCMAKE_SHARED_LINKER_FLAGS="-latomic"       # still failed for ggml-base
```

**Fix that works:** patch the ggml CMakeLists.txt directly to link `libatomic` into the `ggml-base` target:
```bash
echo 'target_link_libraries(ggml-base PRIVATE atomic)' >> ~/llama.cpp/ggml/src/CMakeLists.txt
rm -rf ~/llama.cpp/build && mkdir ~/llama.cpp/build && cd ~/llama.cpp/build
cmake .. -DCMAKE_BUILD_TYPE=Release -DLLAMA_BLAS=OFF
make -j2 llama-cli
```

### 7.5 SmolLM2 download — 401 Unauthorized from wget, then hf-xet wheel hangs

**What you see (attempt 1):**
```bash
wget https://huggingface.co/.../smollm2-135m-instruct-q4_k_m.gguf
# HTTP 401 Unauthorized
```

**What you see (attempt 2):**
```bash
pip install huggingface_hub
# Building wheel for hf-xet (PEP 517) ... hangs 20+ minutes, no output
```

**Why:** Hugging Face has gated some endpoints to redirect through authenticated `hf_hub_download`. And recent versions of `huggingface_hub` depend on `hf-xet`, a Rust wheel that builds from source on ARMv8 — extremely slow and sometimes hangs indefinitely.

**Fix — pin to 0.23.0 (pre-hf-xet) and use the Python API:**
```bash
pip install "huggingface_hub==0.23.0"

python3 - <<'PY'
from huggingface_hub import hf_hub_download
path = hf_hub_download(
    repo_id="bartowski/SmolLM2-135M-Instruct-GGUF",
    filename="SmolLM2-135M-Instruct-Q4_K_M.gguf",
    local_dir="/home/pi/models",
)
print(path)
PY
```
0.23.0 has no `hf-xet` dependency, installs in seconds, and the download completes in ~2 min.

### 7.6 llama-cli flag `-no-cnv` no longer exists

**What you see:**
```
error: invalid argument: -no-cnv
```
when running the smoke-test from older documentation.

**Why:** Recent llama.cpp builds (roughly b8000+) renamed/removed several CLI flags including `-no-cnv` and `--no-display-prompt`. Our `slm_inference.py` used to pass those. We removed them — see [pi/slm_inference.py:117-127](../pi/slm_inference.py).

### 7.7 Model filename case-sensitivity

Linux is case-sensitive. The file downloaded as `SmolLM2-135M-Instruct-Q4_K_M.gguf` (mixed case) but some docs/scripts referred to it as `smollm2-135m-instruct-q4_k_m.gguf` (lowercase), and the Pi reports "file not found".

**Fix:** use exact capitalization everywhere, or apply:
```bash
sed -i 's|smollm2-135m-instruct-q4_k_m.gguf|SmolLM2-135M-Instruct-Q4_K_M.gguf|g' ~/slm_inference.py
```

### 7.8 Pi advice always takes exactly 60 s and falls back to rule-based

**What you see:** every single inference ends with
```
[pi-slm] ERROR llama.cpp timeout (60s); falling back
[pi-slm] INFO advice sim-node-00 (60.00s) -> Conditions stable: maintain current irrigation schedule.
```
even though the terminal clearly shows `llama-cli` generating the advice in ~6 seconds.

**Why (beginner explanation):**
Recent `llama-cli` versions default to **interactive chat mode**: the model generates a response, prints stats, then shows `>` and waits for the user to type the next turn. Our `subprocess.run(timeout=60)` has no way to type `/exit`, so it sits at `>` until the 60-second timer kills it.

**Fix:** send EOF on stdin immediately. When `llama-cli` sees EOF in interactive mode, it exits cleanly right after producing the first response.
```python
proc = subprocess.run(
    [self.llama_bin, "-m", self.model_path, "-p", prompt, ...],
    input="",   # ← sends EOF to stdin immediately
    capture_output=True, text=True, timeout=self.timeout_s,
)
```
See [pi/slm_inference.py:111-140](../pi/slm_inference.py). With this, inferences finish in 6–10 s as expected.

We also added a smarter parser (`_extract_advice`) that finds the model output following `Advice:` and skips banner/stat lines like `[ Prompt: 17.9 t/s ]` and the `build ... model ...` headers.

### 7.9 Dashboard energy chart had Unix timestamps on the X-axis

**Why:** the chart pivoted on `ts` (epoch milliseconds from each decision log). Since different policies have different absolute timestamps, their lines didn't align and the X-axis was unreadable.

**Fix:** pivot on decision index (`range(len(x))`), not timestamp. Every policy now plots on the same 0 … N axis so lines align. See [dashboard/app.py:208-215](../dashboard/app.py).

### 7.10 No password prompt at Pi boot but SSH asks for one

The Pi auto-logs-in on the console after boot (or you set one in Imager) but SSH still needs a real password. If the default `pi/raspberry` doesn't work, reset:
```bash
# On the Pi console (monitor + keyboard):
sudo passwd pi
# then pick a new password
```
Then SSH works.

### 7.11 No card reader

If you have no card reader, **you do not have to re-image** — if the Pi already boots into an OS, just enable SSH via `sudo raspi-config` at the console and continue. Re-imaging is only required if the Pi OS is missing or broken.

### 7.12 Multiple Pythons / stale processes confuse everything

When things stop making sense (orchestrator shows 0 decisions, broker shows traffic but dashboard empty, etc.), blow away stale processes and restart clean:
```powershell
Get-Process python | Stop-Process -Force
Stop-Process -Name mosquitto -Force -ErrorAction SilentlyContinue
```
Then restart Mosquitto → bridge → orchestrator → dashboard in that order.

---

## PART 8 — GENERIC TROUBLESHOOTING

| Symptom | Likely cause | Fix |
|---|---|---|
| ESP32 won't connect to Wi-Fi | 5 GHz SSID, or typo in SSID/password | ESP32 supports 2.4 GHz only; double-check credentials |
| DHT11 reads NaN on node01 | Wrong pin or 5 V used | DATA → GPIO4, VCC → 3V3 |
| ESP32 `MQTT fail rc=-2` | AP isolation or firewall | Use Windows hotspot + open port 1883 (Part 7.2) |
| Pi can't ping laptop | Different Wi-Fi networks | Put all devices on one hotspot |
| `llama.cpp` build fails | Missing libatomic patch | Part 7.4 |
| Model download 401 | wget vs gated HF path | Use `huggingface_hub==0.23.0`, see Part 7.5 |
| Pi advice always 60 s timeout | llama-cli interactive mode | `input=""` fix, see Part 7.8 |
| Dashboard empty | Streamlit session-state threading bug | `@st.cache_resource` fix, see Part 7.1 |
| Orchestrator 0 decisions | Bridge not publishing, stale Python | Kill all Python, restart in order |
| Streamlit auto-refresh stutters | Too-short `refresh_s` | Set slider to 3 s or higher |

---

## PART 9 — PRE-DEMO CHECKLIST

```
□ Windows Mobile Hotspot ON (gateway 192.168.137.1)
□ Laptop firewall: port 1883 allowed
□ main.cpp: WIFI_SSID / WIFI_PASS / MQTT_BROKER="192.168.137.1"
□ DHT11 wired only to node01 (S→GPIO4, +→3V3, -→GND)
□ node02 unwired
□ Both ESP32s flashed (pio run -e node01 / -e node02)
□ node01 serial: T=xx.x H=xx.x act=0
□ node02 serial: no sensor - synthetic T=xx.x H=xx.x act=0
□ Pi booted, SSH works, Wi-Fi connected to 192.168.137.x
□ Pi llama.cpp built (atomic patch applied)
□ Pi model file: ~/models/SmolLM2-135M-Instruct-Q4_K_M.gguf (~105 MB)
□ Pi inference service running and emitting "advice … -> …" lines
□ Laptop: Mosquitto running (port 1883 LISTENING)
□ Laptop: sim bridge (8 sim nodes)
□ Laptop: orchestrator (PPO)
□ Laptop: Streamlit dashboard — sidebar shows "MQTT OK - N msgs"
□ Dashboard fleet grid shows all 10 nodes (2 ESP32 + 8 sim)
□ Dashboard action distribution shows ~99 % local_quant
□ Pi advice section populates within ~1 minute
□ logs/energy_per_task.png and logs/comparison.csv open in a second monitor
```

---

## PART 10 — QUICK REFERENCE COMMANDS

```powershell
# ── LAPTOP ──────────────────────────────────────────────────────
# Broker
& "C:\Program Files\Mosquitto\mosquitto.exe" -c E:\EcoEdge\ecoedge-slm\broker\ecoedge.conf -v

# Everything at once
cd E:\EcoEdge\ecoedge-slm; .venv\Scripts\activate; python launcher\main.py --policy ppo

# Or individually
python sim\edgesim_bridge.py --broker localhost --num 8
python orchestrator\rl_agent.py serve --broker localhost --policy ppo
streamlit run dashboard\app.py -- --broker localhost

# Watch all MQTT traffic
& "C:\Program Files\Mosquitto\mosquitto_sub.exe" -t "#" -v

# Kill everything
Get-Process python | Stop-Process -Force
Stop-Process -Name mosquitto -Force -ErrorAction SilentlyContinue
```

```bash
# ── RASPBERRY PI ────────────────────────────────────────────────
# Inference service
source ~/ecoedge_venv/bin/activate
python3 ~/slm_inference.py --broker 192.168.137.1 \
  --model ~/models/SmolLM2-135M-Instruct-Q4_K_M.gguf \
  --llama ~/llama.cpp/build/bin/llama-cli \
  --llm-timeout 90

# Test llama-cli (note: < /dev/null closes stdin so it exits)
~/llama.cpp/build/bin/llama-cli -m ~/models/SmolLM2-135M-Instruct-Q4_K_M.gguf \
  -p "One irrigation tip in 10 words:" -n 20 < /dev/null

# Watch Pi advice
mosquitto_sub -h 192.168.137.1 -t "ecoedge/pi/advice" -v
```

---

*If something in this guide is wrong, the code is the source of truth: [esp32/src/main.cpp](../esp32/src/main.cpp), [pi/slm_inference.py](../pi/slm_inference.py), [dashboard/app.py](../dashboard/app.py). Read the comments there and in Part 7 — every non-obvious decision has a recorded reason.*
