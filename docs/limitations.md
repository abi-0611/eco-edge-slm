# Limitations

Be honest about these in the report.

- DHT11 accuracy is ±2 °C / ±5% RH. Anomaly labels are noisy by construction.
- SmolLM2-135M is small; advice quality is acceptable for short heuristic
  outputs but should not be deployed verbatim to a real farm without an
  expert in the loop.
- 512 MB Pi Zero 2 W cannot host a 1B+ model. Pi 4 / Pi 5 unlocks Phi-3-mini
  or Gemma-2B if budget allows.
- Power numbers are USB-meter-based (active mode only). Deep-sleep mA is
  taken from the Espressif datasheet, not measured.
- All experiments run on a closed LAN. WAN jitter / cellular links are not
  tested.
- Real/sim mixing assumes identical message envelopes; divergence between
  `ENERGY_MJ_PER_MSG` (sim) and `ENERGY_MJ` (RL env) after recalibration is
  the single biggest footgun — both must be updated together.

## Roadmap

- Replace rule-based ESP32 anomaly with TFLite-Micro int8 MLP (see
  `tinyml/train.py`).
- Swap PPO for QR-DQN or a Decision Transformer to compare sample efficiency.
- Add a LoRaWAN node to extend range beyond Wi-Fi for real farms.
- Federated fine-tuning of SmolLM2 across multiple Pis.
