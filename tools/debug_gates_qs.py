#!/usr/bin/env python3
"""Debug: track which gate blocks every candle."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0002"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.50"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "40"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "2"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "30"
os.environ["AEGIS_QS_STOP_PCT"] = "0.0015"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"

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
rejections = {}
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
        if signals <= 3:
            print(f"SIGNAL {signals} at candle {i}: {r['side']} dev={r.get('kalman_deviation',0)*100:.4f}%")
    else:
        reason = r.get("reason", "unknown")
        key = reason.split(":")[0] if ":" in reason else reason.split(" ")[0]
        rejections[key] = rejections.get(key, 0) + 1

print(f"\nSignals: {signals} / {len(candles)}")
print(f"Rejections: {rejections}")
