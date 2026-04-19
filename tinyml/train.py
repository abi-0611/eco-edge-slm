#!/usr/bin/env python3
"""
Train the tiny anomaly detector for the ESP32 (optional - Phase 8.5).
Input:  data/train.csv with columns: temp, hum, temp_diff, label (0/1)
Output: tinyml/anomaly.tflite AND esp32/src/anomaly_model.h (C byte array)
"""
import os
import sys

import numpy as np
import pandas as pd
import tensorflow as tf

TRAIN_CSV = "data/train.csv"
TFLITE    = "tinyml/anomaly.tflite"
HEADER    = "esp32/src/anomaly_model.h"


def to_c_header(blob: bytes, var_name: str = "anomaly_tflite") -> str:
    lines = [f"const unsigned char {var_name}[] = {{"]
    hexed = ["0x%02x" % b for b in blob]
    for i in range(0, len(hexed), 12):
        lines.append("  " + ", ".join(hexed[i:i + 12]) + ",")
    lines.append("};")
    lines.append(f"const unsigned int {var_name}_len = {len(blob)};")
    return "\n".join(lines) + "\n"


def main():
    if not os.path.isfile(TRAIN_CSV):
        print(f"Missing {TRAIN_CSV}. Collect ~24-48 h of labelled telemetry first.")
        sys.exit(2)

    df = pd.read_csv(TRAIN_CSV)
    X  = df[["temp", "hum", "temp_diff"]].astype("float32").values
    y  = df["label"].astype("int32").values
    mu, sd = X.mean(0), X.std(0)
    Xn = (X - mu) / sd

    m = tf.keras.Sequential([
        tf.keras.Input((3,)),
        tf.keras.layers.Dense(8, activation="relu"),
        tf.keras.layers.Dense(2, activation="softmax"),
    ])
    m.compile("adam", "sparse_categorical_crossentropy", metrics=["accuracy"])
    m.fit(Xn, y, epochs=50, validation_split=0.2, verbose=2)

    c = tf.lite.TFLiteConverter.from_keras_model(m)
    c.optimizations = [tf.lite.Optimize.DEFAULT]

    def rep():
        for i in range(min(200, len(Xn))):
            yield [Xn[i:i + 1]]

    c.representative_dataset = rep
    c.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    c.inference_input_type = c.inference_output_type = tf.int8
    blob = c.convert()

    os.makedirs(os.path.dirname(TFLITE), exist_ok=True)
    with open(TFLITE, "wb") as f:
        f.write(blob)

    os.makedirs(os.path.dirname(HEADER), exist_ok=True)
    with open(HEADER, "w") as f:
        f.write(to_c_header(blob))

    print(f"size={len(blob)} bytes; mu={mu.tolist()}  sd={sd.tolist()}")
    print(f"-> {TFLITE}")
    print(f"-> {HEADER}")


if __name__ == "__main__":
    main()
