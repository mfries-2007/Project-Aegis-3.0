#!/usr/bin/env python3
"""
Simple EMA Trend Following — ETHUSD 1m — $10 Capital
Test if ANY strategy can achieve 80% WR on crypto 1m data
"""
import os
import json
import sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

STARTING_BALANCE = 10.0
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.20

def size_position(balance, entry, stop, lot_size):
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return lot_size
    risk_per_lot = stop_distance * lot_size
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / risk_per_lot
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / (entry * lot_size)
    lots = min(lots, max_lots_by_margin)
    lots = max(lot_size, lots)
    return lots

def run_ema_strategy(symbol, timeframe, max_candles, ema_fast=9, ema_slow=21, target_pct=0.003, stop_pct=0.01):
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

    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]

    # Compute EMAs
    def ema(values, period):
        if len(values) < period:
            return None
        alpha = 2.0 / (period + 1.0)
        result = [values[0]]
        for v in values[1:]:
            result.append(alpha * v + (1.0 - alpha) * result[-1])
        return result

    ema_fast_vals = ema(closes, ema_fast)
    ema_slow_vals = ema(closes, ema_slow)

    equity = STARTING_BALANCE
    open_trade = None
    trades = []

    for i in range(ema_slow, len(candles)):
        close = closes[i]
        fast = ema_fast_vals[i]
        slow = ema_slow_vals[i]

        # Manage open trade
        if open_trade is not None:
            side = open_trade["side"]
            ep = open_trade["entry"]
            sp = open_trade["stop"]
            tp = open_trade["target"]
            lots = open_trade["lots"]

            hit = None
            if side == "BUY":
                if lows[i] <= sp:
                    hit = ("LOSS", sp)
                elif highs[i] >= tp:
                    hit = ("WIN", tp)
            else:
                if highs[i] >= sp:
                    hit = ("LOSS", sp)
                elif lows[i] <= tp:
                    hit = ("WIN", tp)

            if hit:
                rtype, px = hit
                pnl_per_lot = lot_size * 1.0
                pnl = (px - ep) * lots * pnl_per_lot if side == "BUY" else (ep - px) * lots * pnl_per_lot
                fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({"side": side, "entry": ep, "exit": px,
                               "result": rtype, "pnl": pnl - fee, "lots": lots})
                open_trade = None
                continue

        # New entry
        if open_trade is None:
            if close > fast > slow:  # Uptrend
                side = "BUY"
                entry = close
                stop = entry * (1 - stop_pct)
                target = entry * (1 + target_pct)
            elif close < fast < slow:  # Downtrend
                side = "SELL"
                entry = close
                stop = entry * (1 + stop_pct)
                target = entry * (1 - target_pct)
            else:
                continue

            lots = size_position(equity, entry, stop, lot_size)
            from strategy.xrp_scalp.filters import liquidation_guard
            liq_ok, _ = liquidation_guard(entry, stop, leverage=LEVERAGE, balance=equity, lots=lots, lot_size=lot_size)
            if not liq_ok:
                continue
            open_trade = {"side": side, "entry": entry, "stop": stop, "target": target, "lots": lots}

    if open_trade is not None:
        c = closes[-1]
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        pnl_per_lot = lot_size * 1.0
        pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        equity += pnl - fee
        trades.append({"side": side, "entry": ep, "exit": c,
                       "result": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee, "lots": lots})

    wins = [t for t in trades if t["result"] == "WIN"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["result"] == "LOSS"))
    pf = gross_win / gross_loss if gross_loss > 0 else float("inf")
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades),
            "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE}

# Test ETHUSD 1m with EMA crossover
print("=" * 80)
print("EMA Trend Following — ETHUSD 1m — $10 Capital")
print("Target: $15 equity + 80% WR + fee < 12%")
print("=" * 80)

for ema_fast, ema_slow, target, stop in [
    (9, 21, 0.003, 0.01),
    (9, 21, 0.005, 0.01),
    (9, 21, 0.002, 0.005),
    (13, 34, 0.003, 0.01),
    (5, 10, 0.002, 0.005),
]:
    r = run_ema_strategy("ETHUSD", "1m", 50000, ema_fast, ema_slow, target, stop)
    meets_15 = r["equity"] >= 15.0
    meets_wr = r["wr"] >= 80.0
    print(f"  EMA({ema_fast},{ema_slow}) T={target*100:.1f}% S={stop*100:.1f}%: "
          f"{r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, "
          f"EQ=${r['equity']:.4f}, $15={'Y' if meets_15 else 'N'} 80%WR={'Y' if meets_wr else 'N'}")
