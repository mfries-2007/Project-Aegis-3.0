#!/usr/bin/env python3
"""
Full backtest of XRPQuantumScalper with PnL tracking, fees, compounding.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Permissive-but-realistic settings for initial test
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
from config.instruments import MAKER_FEE_RATE, TAKER_FEE_RATE, GST_RATE, FEE_GST_MULTIPLIER

CANDLE_PATH = "data/candles/XRPUSD/1m.json"
STARTING_BALANCE = 1.0

with open(CANDLE_PATH) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data.get("data", list(data.values())[0] if data else []))
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

strategy = XRPQuantumScalper()

equity = STARTING_BALANCE
trades = []
open_trade = None
equity_curve = []
rejections = {}

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": equity,
        "symbol": "XRPUSD",
    }
    result = strategy.evaluate(analysis)

    # Manage open trade exit first
    if open_trade is not None:
        exit_hit = None
        c = float(candles[i]["close"])
        if open_trade["side"] == "BUY":
            if c <= open_trade["stop"]:
                exit_hit = ("LOSS", c, "stop")
            elif c >= open_trade["target"]:
                exit_hit = ("WIN", c, "target")
        else:
            if c >= open_trade["stop"]:
                exit_hit = ("LOSS", c, "stop")
            elif c <= open_trade["target"]:
                exit_hit = ("WIN", c, "target")

        if exit_hit:
            result_type, exit_price, reason = exit_hit
            entry = open_trade["entry"]
            lots = open_trade["lots"]
            if open_trade["side"] == "BUY":
                pnl = (exit_price - entry) * lots
            else:
                pnl = (entry - exit_price) * lots
            # Fees: maker entry (0.02%+GST) + free exit (scalper offer)
            entry_fee = entry * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            exit_fee = 0.0  # scalper offer
            net_pnl = pnl - entry_fee - exit_fee
            equity += net_pnl
            trades.append({
                "side": open_trade["side"], "entry": entry, "exit": exit_price,
                "stop": open_trade["stop"], "target": open_trade["target"],
                "result": result_type, "reason": reason, "pnl": net_pnl,
                "lots": lots, "confidence": open_trade["confidence"],
                "bars_held": i - open_trade["opened_at"],
            })
            open_trade = None
            equity_curve.append(equity)
            continue

    # New entry
    if result.get("valid") and open_trade is None:
        side = result["side"]
        entry = float(candles[i]["close"])
        stop = result["structural_sl"]
        target = result["structural_tp"]
        lots = result["lots"]
        conf = result["confidence"]

        # Check liquidation guard quickly
        from strategy.xrp_scalp.filters import liquidation_guard
        liq_ok, _ = liquidation_guard(entry, stop, leverage=100.0, balance=equity, lots=lots)
        if not liq_ok:
            rejections["liquidation"] = rejections.get("liquidation", 0) + 1
            continue

        open_trade = {
            "side": side, "entry": entry, "stop": stop, "target": target,
            "lots": lots, "confidence": conf, "opened_at": i,
        }
        continue

    if not result.get("valid"):
        reason = result.get("reason", "unknown")
        rejections[reason] = rejections.get(reason, 0) + 1

# Close any open trade at end
if open_trade is not None:
    c = float(candles[-1]["close"])
    entry = open_trade["entry"]
    lots = open_trade["lots"]
    if open_trade["side"] == "BUY":
        pnl = (c - entry) * lots
    else:
        pnl = (entry - c) * lots
    entry_fee = entry * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
    net_pnl = pnl - entry_fee
    equity += net_pnl
    trades.append({
        "side": open_trade["side"], "entry": entry, "exit": c,
        "stop": open_trade["stop"], "target": open_trade["target"],
        "result": "WIN" if pnl > 0 else "LOSS", "reason": "end_of_data",
        "pnl": net_pnl, "lots": lots, "confidence": open_trade["confidence"],
        "bars_held": len(candles) - 1 - open_trade["opened_at"],
    })

# Report
wins = [t for t in trades if t["result"] == "WIN"]
losses = [t for t in trades if t["result"] == "LOSS"]
wr = len(wins) / len(trades) * 100 if trades else 0
gross = sum(t["pnl"] for t in trades)
pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")
dd = 0.0
peak = STARTING_BALANCE
for t in trades:
    equity_after = STARTING_BALANCE + sum(x["pnl"] for x in trades[:trades.index(t)+1])
    peak = max(peak, equity_after)
    dd = max(dd, (peak - equity_after) / peak * 100)

print(f"Total candles: {len(candles)}")
print(f"Total trades: {len(trades)}")
print(f"Wins: {len(wins)}, Losses: {len(losses)}")
print(f"Win rate: {wr:.1f}%")
print(f"Gross PnL: ${gross:.4f}")
print(f"Profit factor: {pf:.2f}")
print(f"Final equity: ${equity:.4f}")
print(f"Total return: {(equity/STARTING_BALANCE - 1)*100:.1f}%")
print(f"Max drawdown: {dd:.1f}%")
print(f"Rejections: {dict(list(rejections.items())[:5])}...")
print()
print("Recent trades:")
for t in trades[-10:]:
    print(f"  {t['side']} {t['entry']:.4f} -> {t['exit']:.4f} {t['result']} pnl=${t['pnl']:.4f} conf={t['confidence']} bars={t['bars_held']}")
