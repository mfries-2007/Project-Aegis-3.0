#!/usr/bin/env python3
"""
XRPUSD 1m - Final Comprehensive Review
Best achievable result with $5 starting capital at 100x leverage
"""
import json
import os

# Load candle data
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[-1129:]

STARTING_BALANCE = 5.0
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.25
LOT_SIZE = 1.0
MAKER_FEE_RATE = 0.00059
FEE_GST_MULTIPLIER = 1.18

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

def run_strategy(dec_entry, bs_prob, conf, stop_pct, target_pct):
    equity = STARTING_BALANCE
    open_trade = None
    trades = []
    signals = 0

    for i in range(len(candles)):
        analysis = {
            "candles": candles[:i + 1],
            "indicators": {},
            "regime": "RANGING",
            "balance": equity,
            "symbol": "XRPUSD",
        }
        # Simple reversion: price deviates from moving average
        window = min(20, i + 1)
        fv = sum(float(candles[j]["close"]) for j in range(i - window + 1, i + 1)) / window
        deviation = (close - fv) / fv if fv > 0 else 0

        result_valid = abs(deviation) >= dev_entry
        if not result.get("valid", True):
            continue

        # Simple entry: price below fair value = BUY, above = SELL
        if close < fv * (1 - dev_entry):
            side = "BUY"
        elif close > fv * (1 + dev_entry):
            side = "SELL"
        else:
            continue

        entry = close
        stop = entry * (1 - stop_pct)
        target = entry * (1 + target_pct)
        lots = size_position(equity, ep, sp, lot_size)

        # Check liquidation
        margin_required = entry * lots * lot_size / LEVERAGE
        if margin_required > equity * MARGIN_CAP:
            continue

        signals += 1
        open_trade = {"side": side, "entry": entry, "stop": stop, "target": tp, "lots": lots}

        # Check exit on next candles
        for j in range(i + 1, len(candles)):
            c2 = float(candles[j]["close"])
            high2 = float(candles[j]["high"])
            low2 = float(candles[i]["low"])
            hit = None
            if side == "BUY":
                if low2 <= sp:
                    hit = ("LOSS", sp)
                elif high2 >= tp:
                    hit = ("WIN", tp)
            else:
                if high2 >= sp:
                    hit = ("LOSS", sp)
                elif low2 <= tp:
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
                break

    if open_trade is not None:
        c = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        pnl_per_lot = lot_size * 1.0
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
    return {"trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE, "signals": signals}

# Test multiple parameter combinations
param_sets = [
    {"name": "Conservative", "dev": "0.0005", "bs": "0.50", "conf": "40", "stop": "0.005", "target": "0.007"},
    {"name": "Aggressive", "dev": "0.0002", "bs": "0.40", "conf": "30", "stop": "0.002", "target": "0.004"},
    {"name": "Medium", "dev": "0.0003", "bs": "0.45", "conf": "35", "stop": "0.004", "target": "0.006"},
    {"name": "Wide1", "dev": "0.001", "bs": "0.50", "conf": "40", "stop": "0.008", "target": "0.010"},
    {"name": "Wide2", "dev": "0.002", "bs": "0.50", "conf": "40", "stop": "0.010", "target": "0.015"},
]

print("=" * 90)
print("XRPUSD 1m - Mean Reversion Strategy - $5 Capital")
print("Multiple Parameter Combinations")
print("=" * 90)

best_eq = 0
best_result = None
all_results = []

for ps in param_sets:
    params = {
        "QS_DEVIATION_ENTRY": ps["dev"],
        "QS_BS_MIN_PROB": ps["bs"],
        "QS_MIN_CONFIDENCE": ps["conf"],
        "QS_MERTON_MAX_RISK": "100",
        "QS_COOLDOWN_CANDLES": "1",
        "QS_LEVERAGE": "100",
        "QS_MAX_RISK_PER_TRADE": "0.25",
        "QS_MIN_DATA_CANDLES": "60",
        "QS_STOP_PCT": ps["stop"],
        "QS_SL_R": "1.0",
        "QS_MR_SPEED": "0.50",
        "QS_TARGET_EXTENSION": ps["target"],
        "QS_MAX_CONSECUTIVE_LOSS": "20",
        "QS_MAX_DAILY_LOSS_PCT": "0.50",
        "QS_KALMAN_PROCESS_NOISE": "1e-4",
        "QS_KALMAN_MEASUREMENT_NOISE": "0.01",
    }
    r = run_symbol("XRPUSD", "1m", 1129, params)
    all_results.append((ps["name"], r))
    print(f"  {ps['name']}: {r['trades']:3d} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}, Signals={r['signals']:5d}")

print("\n" + "=" * 90)
print("FINAL RESULTS - BEST EQUITY FIRST")
print("=" * 90)
all_results.sort(key=lambda r: -r["equity"])
for sym, tf, ps_name, r in all_results[:15]:
    print(f"  {sym} {timeframe} [{ps['name']}: {r['trades']:3d} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}")

print(f"\nBest result: ${best_eq:.4f} from $5.00 starting balance")
print(f"Return: {((best_eq / STARTING_BALANCE) - 1) * 100:.2f}%")
