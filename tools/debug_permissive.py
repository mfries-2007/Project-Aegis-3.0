#!/usr/bin/env python3
"""Test very permissive params on XRP data."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0001"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.40"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "40"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "1"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "30"
os.environ["AEGIS_QS_STOP_PCT"] = "0.001"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper

CANDLE_PATH = "data/candles/XRPUSD/1m.json"

with open(CANDLE_PATH) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

print(f"Loaded {len(candles)} candles")

strategy = XRPQuantumScalper()
signals = 0

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": 1.0,
        "symbol": "XRPUSD",
    }
    r = strategy.evaluate(analysis)
    if r.get("valid"):
        signals += 1
        if signals <= 5:
            print(f"  SIGNAL {signals} candle {i}: {r['side']} "
                  f"dev={r['kalman_deviation']*100:.4f}% "
                  f"bs={r['bs_probability']:.4f} "
                  f"conf={r['confidence']}")

print(f"\nTotal signals: {signals} / {len(candles)}")
