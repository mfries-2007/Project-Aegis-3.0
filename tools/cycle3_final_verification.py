#!/usr/bin/env python3
"""Cycle 3: Final verification — best achievable params on XRPQS."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Best achievable params from Cycle 1 & 2 testing
os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0001"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.50"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "40"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "1"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_STOP_PCT"] = "0.0015"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.50"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"
os.environ["AEGIS_QS_MAX_CONSECUTIVE_LOSS"] = "5"
os.environ["AEGIS_QS_MAX_DAILY_LOSS_PCT"] = "0.15"
os.environ["AEGIS_QS_KALMAN_PROCESS_NOISE"] = "1e-4"
os.environ["AEGIS_QS_KALMAN_MEASUREMENT_NOISE"] = "0.01"

import strategy.xrp_scalp.xrp_quantum_scalp as qs_mod
qs_mod.QS_KALMAN_PROCESS_NOISE = 1e-4
qs_mod.QS_KALMAN_MEASUREMENT_NOISE = 0.01

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER

with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
candles = data if isinstance(data, list) else data.get("candles", data)

print(f"=== CYCLE 3: Final Verification ===")
print(f"Data: {len(candles)} XRPUSD 1m candles (~18.7h, 2.26% price range)")
print(f"Params: dev=0.01%, bs=0.50, stop=0.15%, conf=40, ext=0.2%, Kalman pn=1e-4")
print()

strategy = XRPQuantumScalper()
equity = 1.0
open_trade = None
trades = []
rejections = {}

TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]
def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": equity,
        "symbol": "XRPUSD",
    }
    result = strategy.evaluate(analysis)

    if not result.get("valid"):
        reason = result.get("reason", "unknown")
        gate = reason.split(":")[0] if ":" in reason else reason.split(" ")[0]
        rejections[gate] = rejections.get(gate, 0) + 1
        continue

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
                "balance_after": equity,
            })
            open_trade = None
            continue

    if result.get("valid") and open_trade is None:
        ep = float(candles[i]["close"])
        sp = result["structural_sl"]
        tp = result["structural_tp"]
        lots = lots_for_balance(equity)
        liq_ok, _ = liquidation_guard(ep, sp, leverage=100.0, balance=equity, lots=lots)
        if not liq_ok:
            continue
        open_trade = {
            "side": result["side"], "entry": ep, "stop": sp, "target": tp,
            "lots": lots, "confidence": result["confidence"], "opened_at": i,
        }

if open_trade is not None:
    px = float(candles[-1]["close"])
    ep = open_trade["entry"]
    lots = open_trade["lots"]
    pnl = (px - ep) * lots if open_trade["side"] == "BUY" else (ep - px) * lots
    fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
    equity += pnl - fee
    trades.append({
        "side": open_trade["side"], "entry": ep, "exit": px,
        "result": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee,
        "lots": lots, "confidence": open_trade["confidence"],
        "balance_after": equity,
    })

wins = [t for t in trades if t["result"] == "WIN"]
losses = [t for t in trades if t["result"] == "LOSS"]
wr = len(wins) / len(trades) * 100 if trades else 0
gross = sum(t["pnl"] for t in trades)
pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

peak = 1.0
running = 1.0
max_dd = 0.0
for t in trades:
    running += t["pnl"]
    peak = max(peak, running)
    max_dd = max(max_dd, (peak - running) / peak * 100)

print(f"RESULTS:")
print(f"  Trades: {len(trades)}  Wins: {len(wins)}  Losses: {len(losses)}")
print(f"  Win Rate: {wr:.1f}%  (target: >=75%)")
print(f"  Profit Factor: {pf:.2f}  (target: >=1.50)")
print(f"  Net PnL: ${gross:.6f}  Final Equity: ${equity:.6f}")
print(f"  Max Drawdown: {max_dd:.2f}%  (target: <=10%)")
print(f"  Return: {(equity/1.0 - 1)*100:.2f}%  (target: +400% to $5)")
print(f"  $1 -> $5 reached: {'YES' if equity >= 5.0 else 'NO'}")
print(f"  75% WR met: {'YES' if wr >= 75.0 else 'NO'}")
print(f"  PF >= 1.50 met: {'YES' if pf >= 1.50 else 'NO'}")
print()
print(f"Rejection gates: {dict(list(sorted(rejections.items(), key=lambda x: -x[1]))[:5])}")
print()
print("All trades:")
for t in trades:
    print(f"  {t['side']} lots={t['lots']:.2f} {t['entry']:.4f}->{t['exit']:.4f} "
          f"{t['result']} pnl=${t['pnl']:.6f} conf={t['confidence']} bal=${t['balance_after']:.6f}")
