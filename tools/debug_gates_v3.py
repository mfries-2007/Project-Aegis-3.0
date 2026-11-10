#!/usr/bin/env python3
"""Debug: gate-by-gate rejection with NEW parameters."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0008"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.55"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "60"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "5"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_STOP_PCT"] = "0.0015"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"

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
        if signals <= 5:
            print(f"SIGNAL {signals} at candle {i}: {r['side']} "
                  f"dev={r.get('kalman_deviation',0)*100:.4f}% "
                  f"bs_prob={r.get('bs_probability',0):.4f} "
                  f"conf={r.get('confidence',0)}")
    else:
        reason = r.get("reason", "unknown")
        # Categorize gate
        if "insufficient" in reason:
            gate = "Gate 1: insufficient data"
        elif "ATR" in reason or "volatility" in reason.lower():
            gate = "Gate 2: volatility filter"
        elif "cooldown" in reason:
            gate = "Gate 3: cooldown"
        elif "circuit_breaker" in reason:
            gate = "Gate 12: circuit breaker"
        elif "merton" in reason or "jump" in reason:
            gate = "Gate 5: Merton jump risk"
        elif "deviation" in reason:
            gate = "Gate 6: deviation entry"
        elif "regime" in reason or "fights" in reason:
            gate = "Gate 7: regime filter"
        elif "BS" in reason or "prob" in reason:
            gate = "Gate 8: BS probability floor"
        elif "fee" in reason:
            gate = "Gate 9: fee share"
        elif "liquidation" in reason or "stop too wide" in reason:
            gate = "Gate 10: liquidation guard"
        elif "confidence" in reason:
            gate = "Gate 11: confidence floor"
        else:
            gate = f"Other: {reason[:30]}"
        rejections[gate] = rejections.get(gate, 0) + 1

print(f"\nSignals: {signals} / {len(candles)} candles")
print(f"\nRejection breakdown by gate:")
for gate, count in sorted(rejections.items(), key=lambda x: -x[1]):
    print(f"  {gate}: {count}")
