#!/usr/bin/env python3
"""Debug ETH gate rejections."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0005"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.50"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "50"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "5"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_STOP_PCT"] = "0.002"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper

path = "data/candles/ETHUSD/1m.json"
with open(path) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[:5000]  # subsample

print(f"Loaded {len(candles)} ETH candles")

strategy = XRPQuantumScalper()
rejections = {}
signals = 0

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": 1.0,
        "symbol": "ETHUSD",
    }
    r = strategy.evaluate(analysis)
    if r.get("valid"):
        signals += 1
        if signals <= 3:
            print(f"  SIGNAL {signals} candle {i}: {r['side']} "
                  f"dev={r.get('kalman_deviation',0)*100:.4f}% "
                  f"bs={r.get('bs_probability',0):.4f} "
                  f"jump_risk={r.get('merton_jump_risk',0):.0f}")
    else:
        reason = r.get("reason", "unknown")
        gate = reason.split(":")[0] if ":" in reason else reason.split(" ")[0]
        rejections[gate] = rejections.get(gate, 0) + 1

print(f"\nSignals: {signals} / {len(candles)}")
print(f"Rejections: {dict(list(sorted(rejections.items(), key=lambda x: -x[1]))[:5])}")
