#!/usr/bin/env python3
"""Minimal debug: check if evaluate() returns valid."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.002"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.70"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "65"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "5"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
os.environ["AEGIS_QS_STOP_PCT"] = "0.003"

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper

CANDLE_PATH = "data/candles/XRPUSD/1m.json"

with open(CANDLE_PATH) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data.get("data", list(data.values())[0] if data else []))
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

strategy = XRPQuantumScalper()
equity = 1.0
signals = 0

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": equity,
        "symbol": "XRPUSD",
    }
    r = strategy.evaluate(analysis)
    if r.get("valid"):
        signals += 1
        if signals <= 3:
            print(f"SIGNAL {signals} at candle {i}: {r['side']} lots={r['lots']} conf={r['confidence']}")
        # Don't simulate trade, just count

print(f"\nTotal signals with balance=equity: {signals}")

# Now with balance=1.0 hardcoded
strategy2 = XRPQuantumScalper()
signals2 = 0
for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": 1.0,
        "symbol": "XRPUSD",
    }
    r = strategy2.evaluate(analysis)
    if r.get("valid"):
        signals2 += 1

print(f"Total signals with balance=1.0: {signals2}")
