#!/usr/bin/env python3
"""Focused test of XRPQuantumScalper with permissive settings."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Permissive env for this test
os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.1"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.50"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "50"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_TP_R"] = "0.75"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "1"
os.environ["AEGIS_QS_LEVERAGE"] = "20"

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

trades = []
signals = 0
rejections = {}

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": 1.0,
        "symbol": "XRPUSD",
    }
    result = strategy.evaluate(analysis)
    if not result.get("valid"):
        reason = result.get("reason", "unknown")
        rejections[reason] = rejections.get(reason, 0) + 1
        continue

    signals += 1
    side = result["side"]
    entry = result.get("structural_entry", candles[i]["close"])
    stop = result["structural_sl"]
    target = result["structural_tp"]
    conf = result["confidence"]
    bs_prob = result.get("bs_probability", 0)
    jump_risk = result.get("merton_jump_risk", 0)
    lots = result.get("lots", 1)

    # Track until stop or target hit
    outcome = None
    for j in range(i + 1, min(i + 1 + 120, len(candles))):  # max 2 hours
        c = candles[j]["close"]
        if side == "BUY":
            if c <= stop:
                outcome = ("LOSS", c, j - i)
                break
            if c >= target:
                outcome = ("WIN", c, j - i)
                break
        else:
            if c >= stop:
                outcome = ("LOSS", c, j - i)
                break
            if c <= target:
                outcome = ("WIN", c, j - i)
                break

    if outcome:
        trades.append({
            "side": side, "entry": entry, "stop": stop, "target": target,
            "exit": outcome[1], "result": outcome[0], "bars_held": outcome[2],
            "confidence": conf, "bs_prob": bs_prob, "jump_risk": jump_risk,
            "lots": lots,
        })

print(f"Total signals: {signals}")
print(f"Total completed trades: {len(trades)}")
print(f"Rejection reasons: {rejections}")

if trades:
    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100
    print(f"Wins: {len(wins)}, Losses: {len(losses)}, Win rate: {wr:.1f}%")
    
    # PnL calculation (per lot, $1 per $1 move)
    for t in trades:
        if t["side"] == "BUY":
            t["pnl"] = (t["exit"] - t["entry"]) * t["lots"]
        else:
            t["pnl"] = (t["entry"] - t["exit"]) * t["lots"]
    
    gross = sum(t["pnl"] for t in trades)
    print(f"Gross PnL: ${gross:.4f}")
    print(f"Avg confidence: {sum(t['confidence'] for t in trades) / len(trades):.1f}")
    print(f"Avg BS prob: {sum(t['bs_prob'] for t in trades) / len(trades):.4f}")
    print(f"Avg jump risk: {sum(t['jump_risk'] for t in trades) / len(trades):.1f}")
    
    # Win rate by confidence
    hi_conf = [t for t in trades if t["confidence"] >= 80]
    lo_conf = [t for t in trades if t["confidence"] < 80]
    if hi_conf:
        hi_wr = sum(1 for t in hi_conf if t["result"] == "WIN") / len(hi_conf) * 100
        print(f"High conf (>=80): {len(hi_conf)} trades, WR={hi_wr:.1f}%")
    if lo_conf:
        lo_wr = sum(1 for t in lo_conf if t["result"] == "WIN") / len(lo_conf) * 100
        print(f"Low conf (<80): {len(lo_conf)} trades, WR={lo_wr:.1f}%")
else:
    print("No trades completed.")
