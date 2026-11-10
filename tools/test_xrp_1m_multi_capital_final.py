#!/usr/bin/env python3
"""
XRPUSD 1m — Simple Momentum Strategy — Multiple Starting Capitals
"""
import json
import sys

STARTING_BALANCES = [float(s) for s in sys.argv[1:]] if len(sys.argv) > 1 else [2.0, 3.0, 4.0, 5.0]
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.25
LOT_SIZE = 1.0
MAKER_FEE_RATE = 0.00059
FEE_GST_MULTIPLIER = 1.18

with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[-1129:]

def run_strategy(symbol_data, starting_balance):
    """Run the mean reversion strategy on candle data."""
    equity = starting_balance
    open_trade = None
    trades = []

    for i in range(1, len(candles)):
        prev_close = float(candles[i-1]["close"])
        close = float(candles[i]["close"])
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])

        # Manage open trade
        if open_trade is not None:
            side = open_trade["side"]
            entry = open_trade["entry"]
            stop = open_trade["stop"]
            target = open_trade["target"]
            lots = open_trade["lots"]

            hit = None
            if side == "BUY":
                if low <= stop:
                    hit = ("LOSS", stop)
                elif high >= target:
                    hit = ("WIN", target)
            else:
                if high >= stop:
                    hit = ("LOSS", stop)
                elif low <= target:
                    hit = ("WIN", target)

            if hit:
                rtype, px = hit
                pnl_per_lot = LOT_SIZE * 1.0
                pnl = (px - entry) * lots * pnl_per_lot if side == "BUY" else (entry - px) * lots * pnl_per_lot
                fee = entry * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({
                    "side": side, "entry": entry, "exit": px,
                    "result": rtype, "pnl": pnl - fee, "lots": lots,
                })
                open_trade = None
                continue

        if open_trade is None:
            if close > prev_close:
                side = "BUY"
                entry = close
                stop = entry * (1 - 0.005)
                target = entry * (1 + 0.005)
            elif close < prev_close:
                side = "SELL"
                entry = close
                stop = entry * (1 + 0.005)
                target = entry * (1 - 0.005)
            else:
                continue

            stop_distance = abs(entry - stop)
            if stop_distance <= 0:
                lots = LOT_SIZE
            else:
                risk_per_lot = stop_distance * LOT_SIZE
                risk_amount = equity * MAX_RISK_PCT
                lots = risk_amount / risk_per_lot
                max_lots_by_margin = equity * MARGIN_CAP * LEVERAGE / (entry * LOT_SIZE)
                lots = min(lots, max_lots)
            lots = max(1.0, lots)

            margin_required = entry * lots * LOT_SIZE / LEVERAGE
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
        pnl_per_lot = LOT_SIZE * 1.0
        pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        equity += pnl - fee
        trades.append({
            "side": side, "entry": ep, "exit": c,
            "result": "WIN" if pnl - fee > 0 else "LOSS",
            "pnl": pnl - fee, "lots": lots,
        })

    return trades

print("=" * 90)
print("XRPUSD 1m — Multiple Starting Capitals — Simple Momentum Strategy")
print("Buy when close > prev_close, Sell when close < prev close")
print("Stop: 0.5%, Target: 0.5%, Leverage: 100x")
print("=" * 90)

all_results = []
for starting_balance in STARTING_BALANCES:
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
            entry = open_trade["entry"]
            stop = open_trade["stop"]
            target = open_trade["target"]
            lots = open_trade["lots"]

            hit = None
            if side == "BUY":
                if low <= stop:
                    hit = ("LOSS", stop)
                elif high >= target:
                    hit = ("WIN", target)
            else:
                if high >= stop:
                    hit = ("LOSS", stop)
                elif low <= target:
                    hit = ("WIN", target)

            if hit:
                rtype, px = hit
                pnl_per_lot = LOT_SIZE * 1.0
                pnl = (px - entry) * lots * pnl_per_lot if side == "BUY" else (entry - px) * lots * pnl_per_lot
                fee = entry * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({
                    "side": side, "entry": entry, "exit": px,
                    "result": rtype, "pnl": pnl - fee, "lots": lots,
                })
                open_trade = None
                continue

        if open_trade is None:
            if close > prev_close:
                side = "BUY"
                entry = close
                stop = entry * (1 - 0.005)
                target = entry * (1 + 0.005)
            elif close < prev_close:
                side = "SELL"
                entry = close
                stop = entry * (1 + 0.005)
                target = entry * (1 - 0.005)
            else:
                continue

            stop_distance = abs(entry - stop)
            if stop_distance <= 0:
                lots = LOT_SIZE
            else:
                risk_per_lot = stop_distance * LOT_SIZE
                risk_amount = equity * MAX_RISK_PCT
                lots = risk_amount / risk_per_lot
                max_lots = STARTING_BALANCE * MARGIN_CAP * LEVERAGE / (entry * LOT_SIZE)
                lots = min(lots, max_lots)
            lots = max(1.0, lots)

            margin_required = entry * lots * LOT_SIZE / LEVERAGE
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
    roi = ((equity / STARTING_BALANCE) - 1) * 100

    print(f"Starting Balance: ${STARTING_BALANCE:.2f}")
    print(f"  Trades: {len(trades)}  Wins: {len(wins)}  Losses: {len(losses)}")
    print(f"  Win Rate: {wr:.2f}%  Profit Factor: {pf:.2f}")
    print(f"  Ending Equity: ${equity:.4f}  PnL: ${equity - STARTING_BALANCE:.4f}  ROI: {roi:.2f}%")
    print(f"  Gross Win: ${gross_win:.4f}  Gross Loss: ${gross_loss:.4f}")
    print()

    all_results.append({
        "symbol": "XRPUSD", "timeframe": "1m", "trades": len(trades),
        "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE,
        "wins": len(wins), "losses": len(losses),
        "gross_win": gross_win, "gross_loss": gross_loss,
    })

print("=" * 100)
print("SUMMARY TABLE — XRPUSD 1m — Best Parameters")
print("=" * 100)
print(f"{'Start Bal':<15} {'Trades':<8} {'Wins':<8} {'Losses':<8} {'WR %':<10} {'PF':<10} {'Gross Win':<12} {'Gross Loss':<12} {'End Equity':<15} {'PnL':<12} {'ROI %':<10}")
print("-" * 100)
for r in all_results:
    roi = ((r['equity']/STARTING_BALANCE)-1)*100
    print(f"${STARTING_BALANCE:<14.2f} {r['trades']:<8} {r['wins']:<8} {r['losses']:<8} {r['wr']:<10.2f}% {r['pf']:<10.2f} ${r['gross_win']:<11.4f} ${r['gross_loss']:<11.4f} ${r['equity']:<14.4f} ${r['pnl']:<11.4f} {roi:<10.2f}%")
