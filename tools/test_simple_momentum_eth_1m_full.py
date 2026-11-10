#!/usr/bin/env python3
"""
Simple Momentum Breakout — ETHUSD 1m — $10 Capital
Buy when close > prev close (momentum up), Sell when close < prev close (momentum down)
Very tight target (0.15%), wider stop (0.8%) — within liquidation limits at 100x
"""
import os
import json
import sys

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

def run_simple_momentum(symbol, timeframe, max_candles, target_pct, stop_pct):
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
    signals = 0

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
                trades.append({"side": side, "entry": ep, "exit": px,
                               "result": rtype, "pnl": pnl - fee, "lots": lots})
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

            signals += 1
            lots = size_position(equity, entry, stop, lot_size)
            from strategy.xrp_scalp.filters import liquidation_guard
            liq_ok, _ = liquidation_guard(entry, stop, leverage=LEVERAGE, balance=equity, lots=lots, lot_size=lot_size)
            if not liq_ok:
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
        trades.append({"side": side, "entry": ep, "exit": c,
                       "result": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee, "lots": lots})

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["result"] == "LOSS"))
    pf = gross_win / gross_loss if gross_loss > 0 else float("inf")
    total_move = gross_win + gross_loss
    fee_total = sum(t["lots"] * t["entry"] * MAKER_FEE_RATE * FEE_GST_MULTIPLIER for t in trades)
    fee_share = fee_total / total_move if total_move > 0 else 0
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades),
            "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE,
            "fee_share": fee_share * 100, "signals": signals}

print("=" * 80)
print("Simple Momentum — ETHUSD 1m — $10 Capital — Full 193K candles")
print("Buy when close > prev close, Sell when close < prev close")
print("Target: 0.2%, Stop: 0.8% (within liquidation limits at 100x)")
print("=" * 80)

for target, stop in [(0.001, 0.005), (0.002, 0.005), (0.002, 0.008), (0.003, 0.008), (0.005, 0.01)]:
    r = run_simple_momentum("ETHUSD", "1m", 193000, target, stop)
    meets_15 = r["equity"] >= 15.0
    meets_wr = r["wr"] >= 80.0
    meets_fee = r["fee_share"] <= 12.0
    print(f"  T={target*100:.1f}% S={stop*100:.1f}%: {r['trades']} trades, WR={r['wr']:.1f}%, "
          f"PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, PnL=${r['pnl']:.4f}, "
          f"Signals={r['signals']}, FeeShare={r['fee_share']:.1f}%, "
          f"$15={'Y' if meets_15 else 'N'} 80%WR={'Y' if meets_wr else 'N'} Fee={'Y' if meets_fee else 'N'}")
