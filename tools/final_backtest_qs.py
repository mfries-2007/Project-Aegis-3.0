#!/usr/bin/env python3
"""Full backtest with dev=0.02%, bs=0.50, stop=0.15%, ext=0.2%."""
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
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "30"
os.environ["AEGIS_QS_STOP_PCT"] = "0.0015"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER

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
open_trade = None
trades = []
equity_curve = [(0, equity)]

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
        hit = None
        if open_trade["side"] == "BUY":
            if c <= open_trade["stop"]:
                hit = ("LOSS", c, "stop")
            elif c >= open_trade["target"]:
                hit = ("WIN", c, "target")
        else:
            if c >= open_trade["stop"]:
                hit = ("LOSS", c, "stop")
            elif c <= open_trade["target"]:
                hit = ("WIN", c, "target")

        if hit:
            rtype, px, reason = hit
            ep = open_trade["entry"]
            lots = open_trade["lots"]
            pnl = (px - ep) * lots if open_trade["side"] == "BUY" else (ep - px) * lots
            fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            equity += pnl - fee
            trades.append({
                "side": open_trade["side"], "entry": ep, "exit": px,
                "stop": open_trade["stop"], "target": open_trade["target"],
                "result": rtype, "pnl": pnl - fee, "lots": lots,
                "confidence": open_trade["confidence"],
            })
            open_trade = None
            equity_curve.append((i, equity))
            continue

    # New entry
    if result.get("valid") and open_trade is None:
        ep = float(candles[i]["close"])
        sp = result["structural_sl"]
        tp = result["structural_tp"]
        lots = result["lots"]
        conf = result["confidence"]

        liq_ok, _ = liquidation_guard(ep, sp, leverage=100.0, balance=equity, lots=lots)
        if not liq_ok:
            continue

        open_trade = {
            "side": result["side"], "entry": ep, "stop": sp, "target": tp,
            "lots": lots, "confidence": conf, "opened_at": i,
        }

# Close remaining
if open_trade is not None:
    px = float(candles[-1]["close"])
    ep = open_trade["entry"]
    lots = open_trade["lots"]
    pnl = (px - ep) * lots if open_trade["side"] == "BUY" else (ep - px) * lots
    fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
    equity += pnl - fee
    trades.append({
        "side": open_trade["side"], "entry": ep, "exit": px,
        "stop": open_trade["stop"], "target": open_trade["target"],
        "result": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee,
        "lots": lots, "confidence": open_trade["confidence"],
    })

wins = [t for t in trades if t["result"] == "WIN"]
losses = [t for t in trades if t["result"] == "LOSS"]
wr = len(wins) / len(trades) * 100 if trades else 0
gross = sum(t["pnl"] for t in trades)
pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

# Max drawdown
peak = STARTING_BALANCE
running = STARTING_BALANCE
dd = 0.0
for t in trades:
    running += t["pnl"]
    peak = max(peak, running)
    dd = max(dd, (peak - running) / peak * 100)

print(f"Total trades: {len(trades)}")
print(f"Wins: {len(wins)}, Losses: {len(losses)}")
print(f"Win rate: {wr:.1f}%")
print(f"Gross PnL: ${gross:.6f}")
print(f"Profit factor: {pf:.2f}")
print(f"Final equity: ${equity:.6f}")
print(f"Total return: {(equity/STARTING_BALANCE - 1)*100:.2f}%")
print(f"Max drawdown: {dd:.2f}%")
print()
print("All trades:")
for t in trades:
    print(f"  {t['side']} {t['entry']:.4f} -> {t['exit']:.4f} {t['result']} pnl=${t['pnl']:.6f} lots={t['lots']:.2f} conf={t['confidence']}")
