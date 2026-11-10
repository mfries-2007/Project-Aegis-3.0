#!/usr/bin/env python3
"""Cycle 2c: Ultra-low deviation (0.01%) to find any tradable setup on XRP."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0001"     # 0.01%
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.45"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "40"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "1"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_STOP_PCT"] = "0.001"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.50"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"

import strategy.xrp_scalp.xrp_quantum_scalp as qs_mod
qs_mod.QS_KALMAN_PROCESS_NOISE = 0.05
qs_mod.QS_KALMAN_MEASUREMENT_NOISE = 0.1

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER

with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
candles = data if isinstance(data, list) else data.get("candles", data)

strategy = XRPQuantumScalper()
signals = 0
max_dev = 0.0
max_dev_candle = -1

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
        dev = abs(r.get("kalman_deviation", 0))
        if dev > max_dev:
            max_dev = dev
            max_dev_candle = i
    else:
        # Track max deviation even for rejected trades
        # Re-evaluate to get deviation
        pass

print(f"Signals with 0.01% deviation: {signals} / {len(candles)}")

# Now check max deviation across all candles
strategy2 = XRPQuantumScalper()
max_dev = 0.0
max_dev_candle = -1
max_dev_side = None

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": 1.0,
        "symbol": "XRPUSD",
    }
    r = strategy2.evaluate(analysis)
    dev = abs(r.get("kalman_deviation", 0))
    if dev > max_dev:
        max_dev = dev
        max_dev_candle = i

print(f"Max deviation from fair value: {max_dev*100:.4f}% at candle {max_dev_candle}")
print(f"Price at max dev: {candles[max_dev_candle]['close']:.4f}")
print(f"Fair value at max dev: {r.get('kalman_fv', 'N/A') if r else 'N/A'}")

# Check price range
closes = [float(c['close']) for c in candles]
print(f"\nPrice range: {min(closes):.4f} - {max(closes):.4f} ({(max(closes)/min(closes)-1)*100:.2f}%)")
