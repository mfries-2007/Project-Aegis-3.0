#!/usr/bin/env python3
"""Quick test with permissive params to verify backtest plumbing."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0005"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.50"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "40"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "1"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "30"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
os.environ["AEGIS_QS_STOP_PCT"] = "0.002"

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER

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
trades = []
open_trade = None

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": equity,
        "symbol": "XRPUSD",
    }
    result = strategy.evaluate(analysis)

    # Manage open trade
    if open_trade is not None:
        c = float(candles[i]["close"])
        exit_hit = None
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
            rtype, exit_price, reason = exit_hit
            entry = open_trade["entry"]
            lots = open_trade["lots"]
            if open_trade["side"] == "BUY":
                pnl = (exit_price - entry) * lots
            else:
                pnl = (entry - exit_price) * lots
            entry_fee = entry * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            net_pnl = pnl - entry_fee
            equity += net_pnl
            trades.append({"side": open_trade["side"], "result": rtype, "pnl": net_pnl})
            open_trade = None
            continue

    # New entry
    if result.get("valid") and open_trade is None:
        entry = float(candles[i]["close"])
        stop = result["structural_sl"]
        target = result["structural_tp"]
        lots = result["lots"]

        liq_ok, _ = liquidation_guard(
            entry, stop, leverage=100.0, balance=equity, lots=lots)
        if not liq_ok:
            continue

        open_trade = {
            "side": result["side"], "entry": entry, "stop": stop,
            "target": target, "lots": lots, "opened_at": i,
        }

print(f"Total trades: {len(trades)}")
if trades:
    wins = [t for t in trades if t["result"] == "WIN"]
    wr = len(wins) / len(trades) * 100
    gross = sum(t["pnl"] for t in trades)
    print(f"Win rate: {wr:.1f}%")
    print(f"Gross PnL: ${gross:.6f}")
    print(f"Final equity: ${equity:.6f}")
else:
    print("No trades - checking signal count...")
    strategy2 = XRPQuantumScalper()
    signals = 0
    for i in range(len(candles)):
        analysis = {
            "candles": candles[:i + 1], "indicators": {},
            "regime": "RANGING", "balance": 1.0, "symbol": "XRPUSD",
        }
        if strategy2.evaluate(analysis).get("valid"):
            signals += 1
    print(f"Signals: {signals} / {len(candles)}")
