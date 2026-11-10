#!/usr/bin/env python3
"""
Test XRPUSD, ETHUSD, DOGEUSD 1m with Simple Momentum Strategy - $5 Capital
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

STARTING_BALANCE = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.25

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

def run_strategy(symbol, timeframe, target_pct, stop_pct, max_candles):
    path = f"data/candles/{symbol}/{timeframe}.json"
    with open(path) as f:
        data = json.load(f)
    if isinstance(data, dict):
        candles = data.get("candles", data)
    elif isinstance(data, list):
        candles = data
    else:
        candles = list(data)
    candles = candles[-max_candles:]

    spec = get_spec(symbol)
    lot_size = spec.lot_size

    equity = STARTING_BALANCE
    open_trade = None
    trades = []

    for i in range(1, len(candles)):
        prev_close = float(candles[i-1]["close"])
        close = float(candles[i]["close"])
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])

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
                pnl_per_lot = lot_size * 1.0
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
            if close > prev_close:
                side = "BUY"
                entry = close
                stop = entry * (1 - stop_pct)
                target = entry * (1 + target_pct)
            elif close < prev_close:
                side = "SELL"
                entry = close
                stop = entry * (1 + stop_pct)
                target = entry * (1 - target_pct)
            else:
                continue

            stop_distance = abs(entry - stop)
            if stop_distance <= 0:
                lots = lot_size
            else:
                risk_per_lot = stop_distance * lot_size
                risk_amount = STARTING_BALANCE * MAX_RISK_PCT
                lots = risk_amount / risk_per_lot
                max_lots = STARTING_BALANCE * MARGIN_CAP * LEVERAGE / (entry * lot_size)
                lots = min(lots, max_lots)
            lots = max(1.0, lots)

            margin_required = entry * lots * lot_size / LEVERAGE
            if margin_required > equity * MARGIN_CAP:
                continue

            stop_dist_pct = abs(entry - stop) / entry
            max_stop_pct = (1.0 / LEVERAGE) * 0.8
            if stop_dist_pct > max_stop_pct:
                continue

            open_trade = {"side": side, "entry": entry, "stop": stop, "target": target, "lots": lots}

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
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades),
            "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE,
            "wins": len(wins), "losses": len(losses),
            "gross_win": gross_win, "gross_loss": gross_loss}

targets = [0.002, 0.003, 0.005, 0.01]
stops = [0.002, 0.005, 0.01]

print(f"{"="*90}")
print(f"XRPUSD/ETHUSD/DOGEUSD 1m — $5 Capital Simple Momentum")
print(f"=" * 90)

for symbol in ["XRPUSD", "ETHUSD", "DOGEUSD"]:
    print(f"\n--- {symbol} 1m ---")
    best_eq = 0
    best_result = None
    for target in targets:
        for stop in stops:
            if target <= stop:
                continue
            r = run_symbol(symbol, "1m", 1129 if symbol == "XRPUSD" else 23691, target, stop)
            print(f"  T={target*100:.2f}% S={stop*100:.2f}%: {r['trades']:3d} trades, WR={r['wr']:6.1f}%, PF={r['pf']:6.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}")
            if r['equity'] > best_eq:
                best_eq = r['equity']
                best_result = r
