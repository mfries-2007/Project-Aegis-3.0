#!/usr/bin/env python3
"""
Analyze DOGEUSD 1m candle movement to understand what's tradeable
"""
import os
import json
import numpy as np

path = "data/candles/DOGEUSD/1m.json"
with open(path) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
else:
    candles = data

closes = np.array([float(c["close"]) for c in candles], dtype=np.float64)
highs = np.array([float(c["high"]) for c in candles], dtype=np.float64)
lows = np.array([float(c["low"]) for c in candles], dtype=np.float64)

# Per-candle returns
rets = np.diff(closes) / closes[:-1]
print(f"DOGEUSD 1m: {len(candles)} candles")
print(f"Price: ${closes[0]:.4f} -> ${closes[-1]:.4f}")
print(f"Total return: {(closes[-1]/closes[0]-1)*100:.2f}%")
print(f"")

# Per-candle absolute return %
abs_rets = np.abs(rets)
print(f"Per-candle |return| stats:")
print(f"  Mean: {abs_rets.mean()*100:.3f}%")
print(f"  Median: {np.median(abs_rets)*100:.3f}%")
print(f"  P90: {np.percentile(abs_rets, 90)*100:.3f}%")
print(f"  P95: {np.percentile(abs_rets, 95)*100:.3f}%")
print(f"  P99: {np.percentile(abs_rets, 99)*100:.3f}%")
print(f"  Max: {abs_rets.max()*100:.3f}%")
print(f"")

# Candle range (high-low) as % of close
ranges = (highs - lows) / closes[:-1]
print(f"Per-candle range (high-low) % stats:")
print(f"  Mean: {ranges.mean()*100:.3f}%")
print(f"  Median: {np.median(ranges)*100:.3f}%")
print(f"  P90: {np.percentile(ranges, 90)*100:.3f}%")
print(f"  P95: {np.percentile(ranges, 95)*100:.3f}%")
print(f"  Max: {ranges.max()*100:.3f}%")
print(f"")

# How many candles have >0.1% move?
for threshold in [0.001, 0.002, 0.003, 0.005, 0.01]:
    pct = (abs_rets > threshold).mean() * 100
    print(f"Candles with |return| > {threshold*100:.1f}%: {pct:.1f}%")

print(f"")
# How many candles have range >0.1%?
for threshold in [0.001, 0.002, 0.003, 0.005, 0.01]:
    pct = (ranges > threshold).mean() * 100
    print(f"Candles with range > {threshold*100:.1f}%: {pct:.1f}%")
