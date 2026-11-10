#!/usr/bin/env python3
"""Diagnostic: check deviation and BS probability values on XRPUSD 1m data."""
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from strategy.xrp_scalp.indicators.kalman import kalman_batch
from strategy.xrp_scalp.indicators.black_scholes import BlackScholesScalp, bs_batch

CANDLE_PATH = "data/candles/XRPUSD/1m.json"

with open(CANDLE_PATH) as f:
    data = json.load(f)

if isinstance(data, dict):
    candles = data.get("candles", data.get("data", list(data.values())[0] if data else []))
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

print(f"Total candles: {len(candles)}")
print(f"First candle keys: {list(candles[0].keys()) if candles else 'N/A'}")

closes = np.array([float(c.get("close", c.get("Close", 0))) for c in candles], dtype=np.float64)
highs = np.array([float(c.get("high", c.get("High", 0))) for c in candles], dtype=np.float64)
lows = np.array([float(c.get("low", c.get("Low", 0))) for c in candles], dtype=np.float64)

print(f"Price range: {closes.min():.4f} - {closes.max():.4f}")
print(f"Close[0]: {closes[0]:.4f}, Close[-1]: {closes[-1]:.4f}")

# Kalman batch
fv, trend, dev = kalman_batch(closes, process_noise=1e-4, measurement_noise=0.01)
deviation_pct = (closes - fv) / fv * 100
print(f"Deviation % range: {deviation_pct.min():.4f}% to {deviation_pct.max():.4f}%")
print(f"Max |deviation|: {abs(deviation_pct).max():.4f}%")

# ATR
atr_pct_list = []
for i in range(1, len(closes)):
    tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    atr_pct_list.append(tr / closes[i])
atr_pct = np.array(atr_pct_list)
print(f"ATR % range: {atr_pct.min():.4f}% to {atr_pct.max():.4f}%")
print(f"Mean ATR %: {atr_pct.mean():.4f}%")

# Deviation in ATR units (skip first)
dev_atr = np.abs(deviation_pct[1:]) / (atr_pct * 100)
print(f"Deviation in ATR units: max={dev_atr.max():.2f}, mean={dev_atr.mean():.2f}, p95={np.percentile(dev_atr, 95):.2f}")
print(f"Candles with |dev| >= 0.5 ATR: {(dev_atr >= 0.5).sum()}")
print(f"Candles with |dev| >= 1.0 ATR: {(dev_atr >= 1.0).sum()}")
print(f"Candles with |dev| >= 1.5 ATR: {(dev_atr >= 1.5).sum()}")

# BS probabilities with flipped geometry
probs, entries, targets, stops, vols, drifts = bs_batch(closes, highs, lows, lookback=20, tp_r=0.75, sl_r=1.0)
valid_probs = probs[probs > 0]
print(f"\nBS prob (TP=0.75, SL=1.0): valid={len(valid_probs)}, max={valid_probs.max() if len(valid_probs) else 0:.4f}, mean={valid_probs.mean() if len(valid_probs) else 0:.4f}")

# With mean-reversion drift
mr_speed_per_min = 0.05 / 60.0
count_above_060 = 0
count_above_050 = 0
count_above_075 = 0
for i in range(20, len(closes)):
    dev_i = deviation_pct[i] / 100.0  # fraction
    drift = -dev_i * mr_speed_per_min
    p = BlackScholesScalp.hit_probability(closes[i], targets[i], stops[i], vols[i], 30, drift=drift)
    if p >= 0.60: count_above_060 += 1
    if p >= 0.50: count_above_050 += 1
    if p >= 0.75: count_above_075 += 1
print(f"\nWith MR drift (speed=0.05/hr): prob>=0.60: {count_above_060}, prob>=0.50: {count_above_050}, prob>=0.75: {count_above_075}")

# Try higher MR speed
mr_speed_per_min = 0.20 / 60.0  # 20% per hour
count_above_060 = 0
count_above_075 = 0
for i in range(20, len(closes)):
    dev_i = deviation_pct[i] / 100.0
    drift = -dev_i * mr_speed_per_min
    p = BlackScholesScalp.hit_probability(closes[i], targets[i], stops[i], vols[i], 30, drift=drift)
    if p >= 0.60: count_above_060 += 1
    if p >= 0.75: count_above_075 += 1
print(f"With MR drift (speed=0.20/hr): prob>=0.60: {count_above_060}, prob>=0.75: {count_above_075}")
