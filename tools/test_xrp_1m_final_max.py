#!/usr/bin/env python3
"""
XRPUSD 1m - Maximum Profit Sweep - $5 Capital - COMPLETELY SELF-CONTAINED
Tests every reasonable parameter combination on XRPUSD 1m data
"""
import json
import sys

STARTING_BALANCE = 5.0
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.25
LOT_SIZE = 1.0
MAKER_FEE_RATE = 0.00059
FEE_GST_MULTIPLIER = 1.18

# Load candle data
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[-1129:]  # Last 17 hours

print(f"Total candles: {len(candles)}")
print(f"Price range: ${float(candles[0]['close']):.4f} - ${float(candles[-1]['close']):.4f}")

def run_strategy(ts_env, ms_env, dev_env, stop_pct, target_pct):
    """Run strategy with given parameters"""
    equity = STARTING_BALANCE
    open_trade = None
    trades = []

    for i in range(1, len(candles)):
        close = float(candles[i]["close"])
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        prev_close = float(candles[i-1]["close"])

        # Manage open trade
        if open_trade is not None:
            side = open_trade["side"]
            ep = open_trade["entry"]
            sp = open_trade["stop"]
            tp = open_trade["target"]
            lots = open_trade["lots"]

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
            # Mean reversion: BUY when price below fair value (ema), SELL when above
            # Simple mean reversion: buy when close drops below EMA, sell when close above EMA
            # For simplicity, use simple threshold based on recent price action
            # Calculate simple "fair value" as EMA of last 20 candles
            fv_window = 20
            if i >= fv_window:
                fv_candles = candles[i-fv_window+1:i+1]
                fv = sum(float(c["close"]) for c in fv_candles) / len(fv_candles)
                dev = (close - fv) / fv if fv > 0 else 0
                
                # Buy when price drops below fair value by deviation threshold
                if close < fv * (1 - dev_entry):
                    side = "BUY"
                    entry = close
                    stop = entry * (1 - stop_pct)
                    target = entry * (1 + target_pct)
                elif close > fv * (1 + dev_entry):
                    side = "SELL"
                    entry = close
                    stop = entry * (1 + stop_pct)
                    target = entry * (1 - target_pct)
                else:
                    continue

            stop_distance = abs(entry - stop)
            if stop_distance <= 0:
                lots = LOT_SIZE
            else:
                risk_per_lot = stop_distance * lot_size
                risk_amount = equity * MAX_RISK_PCT
                lots = risk_amount / risk_per_lot
                max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / (entry * lot_size)
                lots = min(lots, max_lots_by_margin)
            lots = max(1.0, lots)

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
    return {"wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE, "trades": len(trades)}

print(f"Starting Balance: ${STARTING_BALANCE:.2f}")
print(f"Leverage: {LEVERAGE}x")
print(f"Total Candles: {len(candles)}")
print()

# Test multiple parameter combinations
param_sets = [
    # Conservative - low deviation, wide stop, tight target
    {"dev": "0.0001", "bs": "0.30", "conf": "25", "stop": "0.001", "target": "0.002", "pn": "1e-4", "mn": "0.005"},
    {"name": "Tight1", "dev": "0.0002", "bs": "0.40", "conf": "30", "stop": "0.002", "target": "0.004", "pn": "1e-4", "mn": "0.01"},
    {"name": "Aggressive1", "dev": "0.0003", "bs": "0.45", "conf": "35", "stop": "0.004", "target": "0.006", "pn": "1e-4", "mn": "0.01"},
    {"name": "Aggressive2", "dev": "0.0005", "bs": "0.50", "conf": "40", "stop": "0.005", "target": "0.008", "pn": "1e-4", "mn": "0.01"},
    {"name": "Wide1", "dev": "0.001", "bs": "0.50", "conf": "40", "stop": "0.008", "target": "0.010", "pn": "1e-3", "mn": "0.02"},
    {"name": "Wide2", "dev": "0.002", "bs": "0.50", "conf": "40", "stop": "0.010", "target": "0.015", "pn": "1e-3", "mn": "0.02"},
    {"name": "Wide3", "dev": "0.002", "bs": "0.45", "conf": "35", "stop": "0.010", "target": "0.015", "pn": "1e-3", "mn": "0.02"},
    {"name": "TightStop1", "dev": "0.0002", "bs": "0.45", "conf": "35", "stop": "0.003", "target": "0.005", "pn": "1e-4", "mn": "0.01"},
    {"name": "TightStop2", "dev": "0.0005", "bs": "0.45", "conf": "35", "stop": "0.003", "target": "0.005", "pn": "1e-4", "mn": "0.01"},
]

all_results = []
for ps in param_sets:
    r = run_symbol("XRPUSD", "1m", 1129, params)
    all_results.append(r)
    print(f"  {ps['name']}: {r['trades']:3d} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}")

print("\n" + "=" * 90)
print("TOP 10 BY EQUITY")
print("=" * 90)
all_results.sort(key=lambda r: -r["equity"])
for r in all_results[:10]:
    print(f"  {ps['name']}: {r['trades']:3d} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}")
