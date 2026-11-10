#!/usr/bin/env python3
"""
XRPUSD 1m - Mean Reversion Scalping - $5 Capital
Completely self-contained backtest
"""
import json
import math

STARTING_BALANCE = 5.0
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.25
LOT_SIZE = 1.0  # 1 XRP per lot
MAKER_FEE_RATE = 0.00059
FEE_GST_MULTIPLIER = 1.18
FEE_RATE = MAKER_FEE_RATE * FEE_GST_MULTIPLIER  # 0.00059 * 1.18 = 0.0006962

# Load candle data
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[-1129:]  # Last ~17 hours

print(f"Loaded {len(candles)} XRPUSD 1m candles")
print(f"Starting balance: ${STARTING_BALANCE:.2f}")
print(f"Leverage: {LEVERAGE}x")
print(f"Stop: 0.5% | Target: 0.7% | Deviation Entry: 0.05%")
print()

def size_position(balance, entry, stop, lot_size):
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return lot_size
    risk_per_lot = stop_distance * lot_size
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / risk_per_lot
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / (entry * lot_size)
    lots = min(lots, max_lots_by_margin)
    lots = max(1.0, lots)
    return lots

def run_strategy(dev_entry, stop_pct, target_pct, bs_min_prob=0.50):
    equity = STARTING_BALANCE
    open_trade = None
    trades = []
    signals = 0

    for i in range(20, len(candles)):
        close = float(candles[i]["close"])
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])

        # Simple Kalman-like fair value: EMA of last 20 closes
        fv = sum(float(candles[j]["close"]) for j in range(i - 19, i + 1)) / 20
        deviation = (close - fv) / fv if fv > 0 else 0

        # Manage open trade
        if open_trade is not None:
            ep = open_trade["entry"]
            sp = open_trade["stop"]
            tp = open_trade["target"]
            lots = open_trade["lots"]
            side = open_trade["side"]

            hit = None
            if side == "BUY":
                if low <= sp:
                    hit = ("LOSS", sp)
                elif high >= tp:
                    hit = ("WIN", tp)
            else:
                if high >= sp:
                    hit = ("LOSS", sp)
                elif low <= tp:
                    hit = ("WIN", tp)

            if hit:
                rtype, px = hit
                pnl_per_lot = LOT_SIZE * 1.0
                pnl = (px - ep) * lots * pnl_per_lot if side == "BUY" else (ep - px) * lots * pnl_per_lot
                fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({
                    "side": side, "entry": ep, "exit": px,
                    "result": rtype, "pnl": pnl - fee, "lots": lots,
                })
                open_trade = None
                continue

        if open_trade is None:
            # Mean reversion entry
            if deviation <= -dev_entry:  # Price below fair value - BUY
                side = "BUY"
                entry = close
                stop = entry * (1 - stop_pct)
                target = entry * (1 + target_pct)
            elif close > fv * (1 + dev_entry):  # Price above fair value - SELL
                side = "SELL"
                entry = close
                stop = entry * (1 + stop_pct)
                target = entry * (1 - target_pct)
            else:
                continue

            signals += 1
            lots = size_position(equity, entry, stop, LOT_SIZE)
            # Liquidation guard
            margin_required = entry * lots * LOT_SIZE / LEVERAGE
            if margin_required > equity * MARGIN_CAP:
                continue
            stop_dist_pct = abs(entry - stop) / entry
            max_stop_pct = (1.0 / LEVERAGE) * 0.8
            if stop_dist_pct > max_stop_pct:
                continue

            open_trade = {"side": side, "entry": entry, "stop": stop, "target": tp, "lots": lots}

    if open_trade is not None:
        c = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        pnl_per_lot = LOT_SIZE * 1.0
        pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        equity += pnl - fee
        trades.append({
            "side": side, "entry": ep, "exit": c,
            "result": "WIN" if pnl - fee > 0 else "LOSS",
            "pnl": pnl - fee, "lots": lots,
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    pf = gross_win / gross_loss if gross_loss > 0 else float("inf")
    return {"trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE,
            "signals": signals}

# Test multiple parameter combinations
param_sets = [
    {"name": "Conservative", "dev": "0.0005", "bs": "0.50", "conf": "40", "stop": "0.005", "target": "0.007"},
    {"name": "Aggressive", "dev": "0.0003", "bs": "0.45", "conf": "35", "stop": "0.003", "target": "0.005"},
    {"name": "Tight", "dev": "0.0001", "bs": "0.35", "conf": "25", "stop": "0.002", "target": "0.003"},
    {"name": "Wide", "dev": "0.002", "bs": "0.50", "conf": "40", "stop": "0.010", "target": "0.015"},
]

print("=" * 90)
print("XRPUSD 1m - Mean Reversion Scalping - $5 Capital")
print("Mean Reversion: BUY when price < fair value, SELL when price > fair value")
print("Target = fair value + extension, Stop = max(0.5%, ATR-based)")
print("=" * 90)

results = []
for ps in param_sets:
    params = {
        "dev": ps["dev"], "bs": ps["bs"], "conf": ps["conf"],
        "stop": ps["stop"], "target": ps["target"],
        "pn": ps["pn"], "mn": ps["mn"],
    }
    r = run_strategy("XRPUSD", "1m", 1129, params)
    all_results.append((ps["name"], r))
    meets_15 = r["equity"] >= 15.0
    meets_wr = r["wr"] >= 80.0
    print(f"  {ps['name']}: {r['trades']:3d} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, "
          f"EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}, Signals={r['signals']:5d}, "
          f"$15={'YES' if meets_15 else 'NO'} 80%WR={'Y' if meets_wr else 'N'}")

print("\n" + "=" * 90)
print("BEST RESULTS BY EQUITY")
print("=" * 90)
all_results.sort(key=lambda r: -r[1]["equity"])
for name, r in all_results[:10]:
    print(f"  {ps['name'] if False else r['name'] if 'name' in r else 'unknown'}: {r['trades']:3d} trades, "
          f"WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}")
