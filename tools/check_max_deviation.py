#!/usr/bin/env python3
"""Compute actual max deviation from Kalman fair value on XRP data."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from strategy.xrp_scalp.indicators.kalman import kalman_batch

with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
candles = data if isinstance(data, list) else data.get("candles", data)

closes = np.array([float(c["close"]) for c in candles], dtype=np.float64)

# Test different Kalman process noise values
for pn in [1e-4, 1e-3, 1e-2, 1e-1, 0.5, 1.0]:
    fv, trend, dev = kalman_batch(closes, process_noise=pn, measurement_noise=0.05)
    max_dev = np.abs(dev).max() * 100
    mean_dev = np.abs(dev).mean() * 100
    p95_dev = np.percentile(np.abs(dev), 95) * 100
    print(f"process_noise={pn:>6}: max_dev={max_dev:.4f}%  mean_dev={mean_dev:.4f}%  p95_dev={p95_dev:.4f}%")

print(f"\nPrice range: {closes.min():.4f} - {closes.max():.4f} ({(closes.max()/closes.min()-1)*100:.2f}%)")
print(f"Candles: {len(closes)}")
