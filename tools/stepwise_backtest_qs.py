#!/usr/bin/env python3
"""
Stepwise lot-sizing backtest for XRPQuantumScalper.

Lot sizing rules (balance tiers, all at 100x leverage):
  $1.00 -> $2.00 : 10 lots per trade
  $2.00 -> $3.00 : 20 lots per trade
  $3.00 -> $4.00 : 40 lots per trade
  $4.00 -> $5.00 : 50 lots per trade

This reduces early risk while compounding grows the account,
then scales lots with balance so each tier risks the same share.
"""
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

with open(CANDLE_PATH) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data.get("data", list(data.values())[0] if data else []))
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

print(f"Loaded {len(candles)} candles")

# Stepwise lot tiers: (min_balance, lots)
LOT_TIERS = [
    (1.00, 10),
    (2.00, 20),
    (3.00, 40),
    (4.00, 50),
    (float("inf"), 50),
]


def lots_for_balance(balance):
    lots = 10
    for min_bal, tier_lots in LOT_TIERS:
        if balance >= min_bal:
            lots = tier_lots
    return lots


strategy = XRPQuantumScalper()
equity = 1.0
open_trade = None
trades = []
tier_changes = []
prev_tier = lots_for_balance(equity)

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
            net = pnl - fee
            equity += net
            trades.append({
                "side": open_trade["side"], "entry": ep, "exit": px,
                "stop": open_trade["stop"], "target": open_trade["target"],
                "result": rtype, "pnl": net, "lots": lots,
                "confidence": open_trade["confidence"],
                "balance_after": equity,
            })
            open_trade = None

            # Track tier changes
            new_tier = lots_for_balance(equity)
            if new_tier != prev_tier:
                tier_changes.append((i, prev_tier, new_tier, equity))
                prev_tier = new_tier
            continue

    # New entry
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

# Close remaining
if open_trade is not None:
    px = float(candles[-1]["close"])
    ep = open_trade["entry"]
    lots = open_trade["lots"]
    pnl = (px - ep) * lots if open_trade["side"] == "BUY" else (ep - px) * lots
    fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
    net = pnl - fee
    equity += net
    trades.append({
        "side": open_trade["side"], "entry": ep, "exit": px,
        "stop": open_trade["stop"], "target": open_trade["target"],
        "result": "WIN" if net > 0 else "LOSS", "pnl": net, "lots": lots,
        "confidence": open_trade["confidence"],
        "balance_after": equity,
    })

wins = [t for t in trades if t["result"] == "WIN"]
losses = [t for t in trades if t["result"] == "LOSS"]
wr = len(wins) / len(trades) * 100 if trades else 0
gross = sum(t["pnl"] for t in trades)
pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

# Max drawdown
peak = 1.0
running = 1.0
dd = 0.0
for t in trades:
    running += t["pnl"]
    peak = max(peak, running)
    dd = max(dd, (peak - running) / peak * 100)

print(f"\n=== Stepwise Lot-Sizing Backtest ===")
print(f"Total candles: {len(candles)}")
print(f"Total trades: {len(trades)}")
print(f"Wins: {len(wins)}, Losses: {len(losses)}")
print(f"Win rate: {wr:.1f}%")
print(f"Gross PnL: ${gross:.6f}")
print(f"Profit factor: {pf:.2f}")
print(f"Final equity: ${equity:.6f}")
print(f"Total return: {(equity/1.0 - 1)*100:.2f}%")
print(f"Max drawdown: {dd:.2f}%")
print(f"Reached $2: {'YES' if equity >= 2.0 else 'NO'}")
print(f"Reached $3: {'YES' if equity >= 3.0 else 'NO'}")
print(f"Reached $4: {'YES' if equity >= 4.0 else 'NO'}")
print(f"Reached $5: {'YES' if equity >= 5.0 else 'NO'}")
print(f"Tier changes: {tier_changes}")
print()
print("All trades:")
for t in trades:
    print(f"  {t['side']} lots={t['lots']} {t['entry']:.4f}->{t['exit']:.4f} "
          f"{t['result']} pnl=${t['pnl']:.6f} bal=${t['balance_after']:.6f} conf={t['confidence']}")
