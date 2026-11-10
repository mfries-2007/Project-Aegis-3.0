#!/usr/bin/env python3
"""
Simple breakout strategy test on ETH/DOGE — pure price action, no Kalman/BS/Merton.
Buy when price breaks above recent high, sell when below recent low.
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]

def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01

def run_breakout(symbol, lookback=20, stop_multiplier=1.0, target_multiplier=2.0,
                 max_candles=5000, leverage=100.0):
    path = f"data/candles/{symbol}/1m.json"
    with open(path) as f:
        data = json.load(f)
    if isinstance(data, dict):
        candles = data.get("candles", data)
    elif isinstance(data, list):
        candles = data
    else:
        candles = list(data)
    candles = candles[:max_candles]

    spec = get_spec(symbol)
    print(f"\n=== {symbol} Simple Breakout (lookback={lookback}, stop={stop_multiplier}x, target={target_multiplier}x) ===")
    print(f"Lot size: {spec.lot_size}, Max leverage: {spec.max_leverage}x")

    equity = 1.0
    open_trade = None
    trades = []
    signals = 0

    for i in range(lookback, len(candles)):
        recent = candles[i - lookback:i]
        recent_high = max(float(c["high"]) for c in recent)
        recent_low = min(float(c["low"]) for c in recent)
        close = float(candles[i]["close"])

        # Manage open trade
        if open_trade is not None:
            c = close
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
                pnl_per_lot_per_dollar = spec.lot_size * 1.0
                pnl = (px - ep) * lots * pnl_per_lot_per_dollar if open_trade["side"] == "BUY" else (ep - px) * lots * pnl_per_lot_per_dollar
                fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({
                    "side": open_trade["side"], "entry": ep, "exit": px,
                    "stop": open_trade["stop"], "target": open_trade["target"],
                    "result": rtype, "pnl": pnl - fee, "lots": lots,
                })
                open_trade = None
                continue

        # New entry — breakout
        if open_trade is None:
            if close > recent_high:
                # Breakout above — BUY
                side = "BUY"
                entry = close
                stop = recent_low
                target = entry + (entry - stop) * target_multiplier / stop_multiplier
                # Adjust: stop distance = entry - stop, target distance = stop_multiplier * stop_dist
                stop_dist = entry - stop
                target = entry + stop_dist * target_multiplier
                signals += 1
            elif close < recent_low:
                # Breakout below — SELL
                side = "SELL"
                entry = close
                stop = recent_high
                stop_dist = stop - entry
                target = entry - stop_dist * target_multiplier
                signals += 1
            else:
                continue

            lots = lots_for_balance(equity)
            # Liquidation check (simplified)
            stop_dist_pct = abs(entry - stop) / entry
            max_stop_pct = (1.0 / leverage) * 0.8
            if stop_dist_pct > max_stop_pct:
                continue

            open_trade = {
                "side": side, "entry": entry, "stop": stop, "target": target,
                "lots": lots, "opened_at": i,
            }

    if open_trade is not None:
        px = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        pnl_per_lot_per_dollar = spec.lot_size * 1.0
        pnl = (px - ep) * lots * pnl_per_lot_per_dollar if open_trade["side"] == "BUY" else (ep - px) * lots * pnl_per_lot_per_dollar
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        equity += pnl - fee
        trades.append({
            "side": open_trade["side"], "entry": ep, "exit": px,
            "result": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee,
            "lots": lots,
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross = sum(t["pnl"] for t in trades)
    pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

    print(f"  Signals: {signals} / {len(candles)}")
    print(f"  Trades: {len(trades)}  WR: {wr:.1f}%  PF: {pf:.2f}")
    print(f"  Net PnL: ${gross:.6f}  Final EQ: ${equity:.6f}")
    return {"symbol": symbol, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity}

results = []
results.append(run_breakout("ETHUSD", lookback=20, stop_multiplier=1.0, target_multiplier=2.0))
results.append(run_breakout("DOGEUSD", lookback=20, stop_multiplier=1.0, target_multiplier=2.0))

print("\n=== SUMMARY ===")
for r in results:
    print(f"  {r['symbol']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}")
