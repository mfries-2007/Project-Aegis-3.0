#!/usr/bin/env python3
"""Debug signal generation with detailed output."""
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
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_STOP_PCT"] = "0.003"
os.environ["AEGIS_QS_SL_R"] = "1.0"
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

s = XRPQuantumScalper()
signals = 0
reasons = {}

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": 1.0,
        "symbol": "XRPUSD",
    }
    r = s.evaluate(analysis)
    if r.get("valid"):
        signals += 1
        print(
            f"SIGNAL candle {i}: {r['side']} close={candles[i]['close']:.4f} "
            f"fv={r['kalman_fv']:.4f} dev={r['kalman_deviation']*100:.4f}% "
            f"bs_prob={r['bs_probability']:.4f} conf={r['confidence']} "
            f"stop={r['structural_sl']:.4f} target={r['structural_tp']:.4f}"
        )
    else:
        reason = r.get("reason", "unknown")
        key = reason.split(" ")[0] if " " in reason else reason
        reasons[key] = reasons.get(key, 0) + 1

print(f"\nSignals: {signals} / {len(candles)} candles")
print(f"Rejections: {reasons}")
