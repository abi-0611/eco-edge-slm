# EcoEdge-SLM — Complete Hardware Setup Guide
**From unboxing to live demo in ~2 hours**

---

## WHAT YOU NEED
- Laptop (Windows, repo already set up at `E:\EcoEdge\ecoedge-slm\`)
- 2× ESP32 DevKit V1 (38-pin)
- **1× DHT11 sensor module** (3-pin breakout board — the blue PCB module, NOT the raw 4-pin component)
- Raspberry Pi 4 (2GB or 4GB)
- MicroSD card (16GB+, Class 10)
- 3× male-to-female jumper wires (for the one DHT11)
- USB-A to Micro-USB cable (per ESP32) — for flashing
- USB-C power supply for Pi 4 (5V / 3A)
- All devices on the SAME Wi-Fi network (your phone hotspot works great)

> **Single sensor setup:** The DHT11 goes on **node01 only**. Node02 has no sensor wired — the firmware automatically generates slow-drifting synthetic readings so both nodes fully participate in the fleet and the dashboard shows live data for both.

---

## PART 1 — CIRCUIT CONNECTIONS

### 1.1 ESP32-node-01 — wire the DHT11 here

The DHT11 **module** (blue PCB with 3 pins) already has the pull-up resistor built in.
Pin order on the module (left to right when facing the sensor side):

```
DHT11 Module         ESP32-node-01 (DevKit V1)
┌────────────┐       ┌─────────────────────────────┐
│ [S] Signal │──────►│ GPIO4  (D4)                 │
│ [+] VCC    │──────►│ 3.3V   (NOT 5V!)            │
│ [-] GND    │──────►│ GND                         │
└────────────┘       └─────────────────────────────┘
```

**ESP32 DevKit V1 pinout reference** (use this to find the pins):

```
         USB PORT
    ┌──────╨──────┐
    │  ESP32      │
3V3 ●             ● GND
 EN ●             ● GPIO23
 VP ●             ● GPIO22
 VN ●             ● TX0
 34 ●             ● RX0
 35 ●             ● GPIO21
 32 ●             ● GND
 33 ●             ● GPIO19
 25 ●             ● GPIO18
 26 ●             ● GPIO5
 27 ●             ● GPIO17
 14 ●             ● GPIO16
 12 ●             ● GPIO4  ← DHT11 DATA pin goes here (node01 only)
GND ●             ● GPIO0
 13 ●             ● GPIO2
 9  ●             ● GPIO15
 10 ●             ● GPIO8
 11 ●             ● GPIO7
    └─────────────┘
         GND ──────────── DHT11 GND
         3V3 ──────────── DHT11 VCC (+)
```

**Wiring for node01 (3 jumper wires):**

| DHT11 Pin | Wire Color (suggested) | ESP32 Pin |
|-----------|----------------------|-----------|
| S (Signal) | Yellow | GPIO4 |
| + (VCC) | Red | 3V3 |
| - (GND) | Black | GND |

**Important:** Use the 3.3V pin, NOT the 5V/VIN pin. DHT11 works fine at 3.3V and ESP32 GPIO is 3.3V logic.

### 1.2 ESP32-node-02 — no wiring needed

Leave node02 **completely unwired** on GPIO4. The firmware detects the missing sensor (DHT reads NaN) and automatically switches to a synthetic mode that generates slow-drifting temperature and humidity values. Node02 will:
- Connect to WiFi and MQTT normally
- Publish telemetry every 10 seconds with synthetic readings
- Receive and execute orchestrator commands
- Appear fully live on the dashboard

```
ESP32-node-02  →  no DHT11 connected
                  firmware handles it automatically
                  serial will show: "no sensor - synthetic T=26.x H=58.x"
```

### 1.3 Visual check before powering up

- **node01**: DHT11 S → GPIO4, + → 3V3, - → GND. No bare wire ends touching the board metal.
- **node02**: Nothing connected to GPIO4. Only USB cable for power/flashing.

---

## PART 2 — LAPTOP PREPARATION

### 2.1 Find your laptop's IP address

Open PowerShell:
```powershell
ipconfig
```
Look for your Wi-Fi adapter section. Note the **IPv4 Address**, e.g., `192.168.1.105`.
This is your `MQTT_BROKER` address that the ESP32s and Pi will connect to.

### 2.2 Verify the project still works

```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate

# Quick smoke test
python -c "from orchestrator.rl_agent import EcoEdgeEnv; e=EcoEdgeEnv(); print('OK')"
# Expected: OK

# Verify model exists
dir models\ppo_ecoedge.zip
# Expected: shows the file ~200KB
```

### 2.3 Start the Mosquitto broker

Open a **dedicated PowerShell window** (keep it open the whole session):
```powershell
# If another Mosquitto is running, stop it first:
Stop-Process -Name mosquitto -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2

# Start with our config:
& "C:\Program Files\Mosquitto\mosquitto.exe" -c E:\EcoEdge\ecoedge-slm\broker\ecoedge.conf -v
```

You should see:
```
1745... mosquitto version 2.x.x starting
1745... Config loaded from ecoedge.conf
1745... Opening ipv4 listen socket on port 1883
```

Keep this window open. The broker must run for everything to work.

---

## PART 3 — FLASH THE ESP32 FIRMWARE

### 3.1 Install PlatformIO (if not already installed)

```powershell
pip install platformio
```

Or install the **PlatformIO IDE extension in VS Code** (recommended for serial monitor).

### 3.2 Edit WiFi credentials and broker IP

Open `E:\EcoEdge\ecoedge-slm\esp32\src\main.cpp` in any editor.
Change **lines 21–23**:

```cpp
static const char*    WIFI_SSID   = "YOUR_WIFI_SSID";      // ← your hotspot/router SSID
static const char*    WIFI_PASS   = "YOUR_WIFI_PASSWORD";   // ← your Wi-Fi password
static const char*    MQTT_BROKER = "192.168.1.105";        // ← your laptop IP from Step 2.1
```

**Save the file.**

> **Note:** `TELEMETRY_PERIOD_MS` is already set to `10000` (10 seconds) in the firmware — no change needed. This gives fast-moving charts during the demo.

### 3.3 Flash ESP32 Node 1

Connect the first ESP32 via USB. Find which COM port it appears as:
```powershell
# In Device Manager (devmgmt.msc) look for "Silicon Labs CP210x" or "CH340"
# It will be COMx (e.g., COM4)
```

```powershell
cd E:\EcoEdge\ecoedge-slm\esp32

# Flash and open serial monitor (replace COM4 with your actual port)
pio run -e node01 -t upload --upload-port COM4
```

Watch for:
```
Connecting...........
Chip is ESP32-D0WDQ6
Uploading .pioenvs/node01/firmware.bin
Writing at 0x00010000... (100 %)
Hash of data verified.
Leaving...
Hard resetting via RTS pin...
```

Then open serial monitor:
```powershell
pio device monitor --port COM4 --baud 115200
```

Expected output (within 10 seconds of first tick):
```
=== EcoEdge-SLM node esp32-node-01 booting ===
...[WiFi] connected, IP: 192.168.1.xxx  RSSI=-52
[esp32-node-01] MQTT connect... OK
[esp32-node-01] T=27.0 H=62.0 act=0
```

If you see `DHT NaN` or `no sensor - synthetic` on node01 → recheck the GPIO4 wire connection.

### 3.4 Flash ESP32 Node 2

Connect the second ESP32 **with no DHT11 wired** (USB cable only, no jumper wires needed):
```powershell
pio run -e node02 -t upload --upload-port COM5
pio device monitor --port COM5 --baud 115200
```

Expected output — note the `no sensor - synthetic` line, this is **correct**:
```
=== EcoEdge-SLM node esp32-node-02 booting ===
[esp32-node-02] WiFi OK 192.168.1.xxx RSSI=-55
[esp32-node-02] MQTT connect... OK
[esp32-node-02] no sensor - synthetic T=26.1 H=58.4 act=0
```

Node02 publishes full telemetry with synthetic readings. The orchestrator and dashboard treat it identically to a real sensor node.

### 3.5 Verify ESP32s appear on the broker

In the Mosquitto window you should see:
```
New connection from 192.168.1.xxx on port 1883
New client connected from 192.168.1.xxx as esp32-node-01
New client connected from 192.168.1.xxx as esp32-node-02
```

To verify telemetry is arriving (new PowerShell window):
```powershell
& "C:\Program Files\Mosquitto\mosquitto_sub.exe" -t "ecoedge/node/#" -v
```
Every 10 seconds you should see JSON payloads — real temp/humidity from node01, synthetic values from node02.

---

## PART 4 — RASPBERRY PI 4 SETUP

This takes about 45–60 minutes total (mostly downloads).

### 4.1 Flash Raspberry Pi OS

1. Download **Raspberry Pi Imager**: https://www.raspberrypi.com/software/
2. Insert MicroSD card into laptop
3. Open Imager → **Choose OS** → Raspberry Pi OS Lite (64-bit) — no desktop needed
4. Click the ⚙️ gear icon (Advanced Options):
   - Enable SSH ✓
   - Set username: `pi`, password: `ecoedge`
   - Configure Wi-Fi: enter your hotspot SSID and password
   - Set hostname: `ecoedge-pi`
5. Click **Write** and wait (~5 minutes)

### 4.2 Boot the Pi and find its IP

Insert MicroSD into Pi, connect power. Wait 60 seconds.

Find Pi's IP:
```powershell
# Option A: ping the hostname
ping ecoedge-pi.local

# Option B: check your router's DHCP table
# Option C: use a network scanner like 'arp -a' and look for the Pi's MAC
arp -a
```

SSH into the Pi:
```powershell
ssh pi@ecoedge-pi.local
# or: ssh pi@192.168.x.x
# Password: ecoedge
```

### 4.3 Install system dependencies on the Pi

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-pip python3-venv git cmake build-essential
```

### 4.4 Install Python packages on the Pi

```bash
python3 -m venv ~/ecoedge_venv
source ~/ecoedge_venv/bin/activate
pip install paho-mqtt==2.1.0 numpy psutil
```

### 4.5 Copy the Pi inference script to the Pi

On your **laptop** (new PowerShell window):
```powershell
scp E:\EcoEdge\ecoedge-slm\pi\slm_inference.py pi@ecoedge-pi.local:/home/pi/slm_inference.py
```

### 4.6 Build llama.cpp on the Pi

```bash
# On the Pi:
cd ~
git clone https://github.com/ggerganov/llama.cpp
cd llama.cpp
mkdir build && cd build
cmake .. -DLLAMA_BLAS=OFF -DCMAKE_BUILD_TYPE=Release
make -j4 llama-cli
# This takes ~15 minutes on Pi 4
```

### 4.7 Download the SmolLM2 GGUF model

```bash
# On the Pi:
mkdir -p ~/models
cd ~/models

# Download SmolLM2-135M-Instruct Q4_K_M (about 90MB)
wget -q --show-progress \
  "https://huggingface.co/HuggingFaceTB/smollm2-135m-instruct-gguf/resolve/main/smollm2-135m-instruct-q4_k_m.gguf" \
  -O smollm2-135m-instruct-q4_k_m.gguf
```

If `wget` is slow, you can download it on your laptop and `scp` it:
```powershell
# On laptop — download first:
# https://huggingface.co/HuggingFaceTB/smollm2-135m-instruct-gguf/resolve/main/smollm2-135m-instruct-q4_k_m.gguf
# Then copy to Pi:
scp C:\Users\<you>\Downloads\smollm2-135m-instruct-q4_k_m.gguf pi@ecoedge-pi.local:/home/pi/models/
```

### 4.8 Test llama.cpp works

```bash
# On the Pi:
~/llama.cpp/build/bin/llama-cli \
  -m ~/models/smollm2-135m-instruct-q4_k_m.gguf \
  -p "Give one irrigation tip in 10 words:" \
  -n 20 --temp 0.3 -no-cnv
```

You should see text output in a few seconds. If it works, you're ready.

### 4.9 Start the Pi inference service

```bash
# On the Pi — replace 192.168.1.105 with your laptop's IP:
source ~/ecoedge_venv/bin/activate
python3 ~/slm_inference.py \
    --broker 192.168.1.105 \
    --model ~/models/smollm2-135m-instruct-q4_k_m.gguf \
    --llama ~/llama.cpp/build/bin/llama-cli
```

Expected output:
```
[pi-slm] MQTT connected rc=ReasonCode(Success)
[pi-slm] inference worker started (model=smollm2-135m-instruct-q4_k_m.gguf)
```

The Pi will now listen for telemetry and publish irrigation advice every time it sees 5 readings from a node.

---

## PART 5 — RUNNING THE FULL STACK

Now all components are ready. Run everything from your laptop.

### 5.1 Open 4 PowerShell windows

Keep each window open in its own tab.

**Window 1 — Mosquitto broker** (already running from Part 2):
```
Stays open, no action needed.
```

**Window 2 — Simulation bridge** (8 virtual nodes):
```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
python sim\edgesim_bridge.py --broker localhost --num 8 --seed 42
```

**Window 3 — PPO Orchestrator**:
```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
python orchestrator\rl_agent.py serve --broker localhost --policy ppo --model models\ppo_ecoedge.zip
```

Expected:
```
[orch] Loaded PPO model: models/ppo_ecoedge.zip
[orch] MQTT connected rc=ReasonCode(Success)
[orch] decisions=20  recent action dist={'local_quant': 18, ...}
```

**Window 4 — Streamlit Dashboard**:
```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
streamlit run dashboard\app.py
```

Open browser at **http://localhost:8501**

### 5.2 Alternatively — use the one-command launcher

```powershell
cd E:\EcoEdge\ecoedge-slm
.venv\Scripts\activate
python launcher\main.py --policy ppo
```

This starts the bridge, orchestrator, and dashboard automatically and opens the browser.

To also stream Pi logs in the same window (great for demo — shows advice appearing in real time):
```powershell
python launcher\main.py --policy ppo --pi-host pi@ecoedge-pi.local
```

### 5.3 What you should see on the dashboard

Within 15–30 seconds:
- **Fleet grid**: All 8 sim nodes + 2 ESP32 real nodes showing green status
- **Action distribution**: ~99% `local_quant` (PPO's learned optimal action)
- **Temperature chart**: Real temp from node01 + synthetic drift from node02 + sim node readings
- **Pi advice**: Every few minutes, irrigation advice from SmolLM2 appears in the Pi section

---

## PART 6 — DEMO SCRIPT (3 minutes)

Follow this script exactly for the presentation. Practise it once before the real demo.

### Minute 0:00–0:20 — Opening hook

> "Edge AI systems on farms waste up to half their battery routing sensor data to the wrong place. We built EcoEdge-SLM — a reinforcement learning orchestrator that runs on ₹3,500 of real hardware and cuts energy use by 50% while maintaining 100% uptime even during network outages."

*Point to the hardware on the table: 2 ESP32s (one with DHT11 wired), the Pi, the laptop.*

### Minute 0:20–0:45 — Hardware overview

> "This is the complete fleet. Two ESP32 microcontrollers — one with a live DHT11 temperature/humidity sensor, one demonstrating sensor-less synthetic operation — ₹300 total. A Raspberry Pi 4 running a quantized 135-million-parameter language model for irrigation advice — ₹2,000. And a laptop acting as the MQTT broker and PPO orchestrator. Total hardware: under ₹3,500."

*Show the wiring on node01. Open serial monitors — node01 shows real readings, node02 shows synthetic.*

### Minute 0:45–1:15 — Architecture

*Open the dashboard. Point to different sections.*

> "All devices communicate over MQTT — a lightweight pub-sub protocol designed for IoT. The dashboard shows our full fleet: 2 real ESP32 nodes and 8 simulated virtual nodes. Every 10 seconds, each node sends a reading. The orchestrator — running PPO, a reinforcement learning algorithm from Stable-Baselines3 — decides in milliseconds what to do with each reading."

*Show the action distribution pie: 99% local_quant.*

> "The PPO policy learned that `local_quant` — quantized local inference at 90mJ — is optimal under clean conditions. That's 50% less energy than always running the full model at 180mJ."

### Minute 1:15–2:00 — Live outage demo

*Go to dashboard sidebar. Click the **"30 s @ 50%"** outage button.*

> "Now I'm simulating a network outage — 50% of cloud packets are being dropped. Watch what happens."

*Wait 10 seconds. Point to the action distribution.*

> "PPO immediately shifts to 100% local processing. It learned during training that cloud paths under high loss waste energy AND fail tasks. The `cloud_only` baseline would lose half its tasks right now — PPO loses zero."

*Point to node01 serial monitor — real DHT11 readings still arriving every 10 seconds.*

> "The real sensor node is still reporting live temperature. Nothing stopped."

*After 30 seconds, outage clears automatically.*

> "Network restored. Policy stays on local_quant. No human intervention needed."

### Minute 2:00–2:30 — Results

*Open `logs/energy_per_task.png` (double-click the file or show in dashboard).*

> "Here are the measured results across 400 decisions per policy:
> - static_local: 180mJ per task, 800ms latency
> - PPO: 90mJ per task, 404ms latency — **50% energy saving, 50% faster responses**
> - Under 50% outage, cloud_only fails half its tasks. PPO: zero failures."

*Show `logs/comparison.csv` in Excel or the terminal.*

### Minute 2:30–3:00 — Closing

> "Entire stack — free and open-source. Mosquitto, SimPy, Stable-Baselines3, llama.cpp, Streamlit. No paid APIs, no cloud subscription. Built and tested in 24 hours on this hardware. The model is 200KB. It runs on a laptop CPU."

*Return to dashboard showing all-green fleet.*

> "This is EcoEdge-SLM. Thank you."

---

## PART 7 — TROUBLESHOOTING

### ESP32 won't connect to WiFi
- Double-check SSID and password in `main.cpp` (case-sensitive)
- Ensure your hotspot/router is on 2.4GHz — ESP32 does NOT support 5GHz
- Try moving ESP32 closer to router

### DHT11 reads NaN on node01
- Recheck: DATA → GPIO4 (not GPIO2, not GPIO5)
- Recheck: VCC → 3V3 (not 5V)
- Some DHT11s need a 10kΩ pull-up resistor between DATA and VCC if not using the module PCB. The blue PCB module has it built in.
- Try `delay(2000)` — DHT11 needs 2 seconds to stabilize after power-on

> **node02 showing "no sensor - synthetic" is normal and expected** — it has no DHT11 wired and the firmware handles this automatically.

### ESP32 connects to MQTT but orchestrator doesn't see it
- Verify broker is running: `netstat -an | findstr 1883` — should show LISTENING
- Check ESP32 serial: `MQTT connect... OK` means it's connected
- Check laptop Windows Firewall — allow inbound TCP port 1883:
  ```powershell
  New-NetFirewallRule -DisplayName "MQTT" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
  ```

### Pi can't connect to broker
- Verify laptop IP: `ipconfig` — use the Wi-Fi IPv4, not 127.0.0.1
- Verify Pi is on same network as laptop
- Test from Pi: `ping 192.168.1.105` (use your actual laptop IP)
- Test MQTT from Pi: `mosquitto_sub -h 192.168.1.105 -t "test" -v`

### llama.cpp build fails on Pi
- Ensure cmake ≥ 3.14: `cmake --version`
- If it fails on `make -j4`, try `make -j2` (less RAM pressure)
- If Pi 4 RAM is too low during build, add swap: `sudo dphys-swapfile swapoff && sudo sed -i 's/CONF_SWAPSIZE=100/CONF_SWAPSIZE=512/' /etc/dphys-swapfile && sudo dphys-swapfile setup && sudo dphys-swapfile swapon`

### Orchestrator shows 0 decisions
- Check bridge is running: Window 2 should show `[sim_farm0] published telemetry`
- Check both are using same broker (localhost vs IP)
- Kill stale Python processes: `Get-Process python | Stop-Process -Force`

### Dashboard shows no data
- Ensure orchestrator is running and publishing to `ecoedge/orchestrator/decision`
- Check the CSV: `cat logs\decisions.csv` — should have rows
- Hard refresh browser: Ctrl+Shift+R

---

## PART 8 — FULL STACK STARTUP CHECKLIST

Use this as your pre-demo checklist:

```
□ Laptop IP noted:  192.168.___.___ (from ipconfig)
□ ESP32 main.cpp WIFI_SSID updated
□ ESP32 main.cpp WIFI_PASS updated
□ ESP32 main.cpp MQTT_BROKER updated with laptop IP
□ DHT11 wired to node01 only  (S→GPIO4, +→3V3, -→GND)
□ node02 has NO sensor wired  (USB cable only for power/flash)
□ Both ESP32s flashed (pio run -e node01 / -e node02)
□ node01 serial shows:  T=xx.x H=xx.x act=0
□ node02 serial shows:  no sensor - synthetic T=xx.x H=xx.x act=0
□ Pi SSH accessible: ssh pi@ecoedge-pi.local
□ Pi inference service started (slm_inference.py running)
□ Mosquitto broker running on laptop (port 1883)
□ sim/edgesim_bridge.py running (8 virtual nodes publishing)
□ orchestrator/rl_agent.py serve --policy ppo running
□ Dashboard at http://localhost:8501 shows fleet nodes
□ esp32-node-01 and esp32-node-02 both visible in dashboard
□ Pi advice section showing (ecoedge/pi/advice messages)
□ logs/energy_per_task.png open and ready to show
□ logs/comparison.csv open in Excel ready to show
```

---

## PART 9 — QUICK REFERENCE COMMANDS

```powershell
# ── LAPTOP ──────────────────────────────────────────────────────
# Start broker
& "C:\Program Files\Mosquitto\mosquitto.exe" -c E:\EcoEdge\ecoedge-slm\broker\ecoedge.conf -v

# Start everything (one command)
cd E:\EcoEdge\ecoedge-slm && .venv\Scripts\activate && python launcher\main.py --policy ppo

# OR start individually:
python sim\edgesim_bridge.py --broker localhost --num 8
python orchestrator\rl_agent.py serve --broker localhost --policy ppo
streamlit run dashboard\app.py

# Watch all MQTT traffic
& "C:\Program Files\Mosquitto\mosquitto_sub.exe" -t "#" -v

# Watch only orchestrator decisions
& "C:\Program Files\Mosquitto\mosquitto_sub.exe" -t "ecoedge/orchestrator/decision" -v

# Kill all Python processes (clean slate)
Get-Process python | Stop-Process -Force
```

```bash
# ── RASPBERRY PI ────────────────────────────────────────────────
# Start inference service
source ~/ecoedge_venv/bin/activate
python3 ~/slm_inference.py --broker 192.168.x.x \
  --model ~/models/smollm2-135m-instruct-q4_k_m.gguf \
  --llama ~/llama.cpp/build/bin/llama-cli

# Test llama.cpp directly
~/llama.cpp/build/bin/llama-cli -m ~/models/smollm2-135m-instruct-q4_k_m.gguf \
  -p "One irrigation tip in 10 words:" -n 20 -no-cnv

# Watch Pi advice on broker
mosquitto_sub -h localhost -t "ecoedge/pi/advice" -v
```

---

*Good luck with the presentation. The system works — you've already validated every component in simulation.*
