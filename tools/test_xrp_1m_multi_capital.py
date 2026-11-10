#!/usr/bin/env python3
"""
XRPUSD 1m — Multiple Starting Capitals ($2, $3, $4, $5)
Best parameters from exhaustive testing
"""
import os
import json
import sys
import importlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

STARTING_BALANCES = [2.0, 3.0, 4.0, 5.0]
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

def run_symbol(symbol, timeframe, max_candles, params, starting_balance):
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

    import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
    for k, v in params.items():
        os.environ[k] = str(v)
    importlib.reload(ts_mod)
    from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper as TS

    strategy = TS()
    equity = starting_balance
    open_trade = None
    trades = []
    signals = 0
    fee_total = 0.0

    for i in range(len(candles)):
        analysis = {
            "candles": candles[:i + 1],
            "indicators": {},
            "regime": "RANGING",
            "balance": equity,
            "symbol": symbol,
        }
        result = strategy.evaluate(analysis)

        exit_reason = result.get("exit_reason")
        if exit_reason and open_trade is not None:
            ep = open_trade["entry"]
            lots = open_trade["lots"]
            side = open_trade["side"]
            c = float(candles[i]["close"])
            pnl_per_lot = lot_size * 1.0
            pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
            fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            fee_total += fee
            equity += pnl - fee
            trades.append({
                "side": side, "entry": ep, "exit": c,
                "result": "WIN" if pnl - fee > 0 else "LOSS",
                "pnl": pnl - fee, "lots": lots,
            })
            open_trade = None
            continue

        if not result.get("valid"):
            continue

        signals += 1
        ep = float(candles[i]["close"])
        sp = result["structural_sl"]
        tp = result["structural_tp"]
        lots = size_position(equity, ep, sp, lot_size)
        liq_ok, _ = liquidation_guard(ep, sp, leverage=LEVERAGE, balance=equity, lots=lots, lot_size=lot_size)
        if not liq_ok:
            continue
        open_trade = {"side": result["side"], "entry": ep, "stop": sp, "target": tp, "lots": lots}

    if open_trade is not None:
        c = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        pnl_per_lot = lot_size * 1.0
        pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        fee_total += fee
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
    total_move = gross_win + gross_loss
    fee_total_calc = sum(t["lots"] * t["entry"] * MAKER_FEE_RATE * FEE_GST_MULTIPLIER for t in trades)
    fee_share = fee_total_calc / total_move if total_move > 0 else 0
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades),
            "wr": wr, "pf": pf, "equity": equity, "pnl": equity - starting_balance,
            "fee_share": fee_share * 100, "signals": signals,
            "wins": len(wins), "losses": len(losses),
            "gross_win": gross_win, "gross_loss": gross_loss}

param_sets = [
    {"name": "Best_From_$10", "dev": "0.0005", "bs": "0.50", "conf": "40", "stop": "0.005", "target": "0.007", "pn": "1e-4", "mn": "0.01"},
]

print("=" * 100)
print("XRPUSD 1m — Multiple Starting Capitals — Best Parameters")
print("QS_DEVIATION_ENTRY=0.0005, QS_BS_MIN_PROB=0.50, QS_MIN_CONFIDENCE=40")
print("QS_STOP_PCT=0.005, QS_TARGET_EXTENSION=0.007")
print("=" * 100)

all_results = {}
for starting_balance in STARTING_BALANCES:
    params = {
        "QS_DEVIATION_ENTRY": "0.0005",
        "QS_BS_MIN_PROB": "0.50",
        "QS_MIN_CONFIDENCE": "40",
        "QS_MERTON_MAX_RISK": "100",
        "QS_COOLDOWN_CANDLES": "1",
        "QS_LEVERAGE": "100",
        "QS_MAX_RISK_PER_TRADE": "0.25",
        "QS_MIN_DATA_CANDLES": "60",
        "QS_STOP_PCT": "0.005",
        "QS_SL_R": "1.0",
        "QS_MR_SPEED": "0.50",
        "QS_TARGET_EXTENSION": "0.007",
        "QS_MAX_CONSECUTIVE_LOSS": "20",
        "QS_MAX_DAILY_LOSS_PCT": "0.50",
        "QS_KALMAN_PROCESS_NOISE": "1e-4",
        "QS_KALMAN_MEASUREMENT_NOISE": "0.01",
    }
    r = run_symbol("XRPUSD", "1m", 1129, params, starting_balance)
    all_results[starting_balance] = r
    print(f"\n{'='*90}")
    print(f"Starting Balance: ${starting_balance:.2f}")
    print(f"{'='*90}")
    print(f"  Trades:         {r['trades']}")
    print(f"  Wins:           {r['wins']}")
    print(f"  Losses:         {r['losses']}")
    print(f"  Win Rate:       {r['wr']:.2f}%")
    print(f"  Profit Factor:  {r['pf']:.2f}")
    print(f"  Signals:        {r['signals']}")
    print(f"  Fee Share:      {r['fee_share']:.2f}%")
    print(f"  Starting Bal:   ${starting_balance:.2f}")
    print(f"  Ending Equity:  ${r['equity']:.4f}")
    print(f"  Net PnL:        ${r['pnl']:.4f}")
    print(f"  ROI:            {((r['equity']/starting_balance)-1)*100:.2f}%")
    print(f"  Gross Win:      ${r['gross_win']:.4f}")
    print(f"  Gross Loss:     ${r['gross_loss']:.4f}")
    print(f"  Target $15:     {'YES' if r['equity'] >= 15.0 else 'NO'}")
    print(f"  Target 80% WR:  {'YES' if r['wr'] >= 80 else 'NO'}")

print("\n" + "=" * 100)
print("SUMMARY TABLE — XRPUSD 1m — Best Parameters")
print("=" * 100)
print(f"{'Start Bal':<15} {'Trades':<8} {'Wins':<8} {'Losses':<8} {'WR %':<10} {'PF':<10} {'Gross Win':<12} {'Gross Loss':<12} {'End Equity':<15} {'PnL':<12} {'ROI %':<10} {'Fee %':<10}")
print("-" * 100)
for starting_balance in STARTING_BALANCES:
    r = all_results[starting_balance]
    roi = ((r['equity']/starting_balance)-1)*100
    print(f"${starting_balance:<14.2f} {r['trades']:<8} {r['wins']:<8} {r['losses']:<8} {r['wr']:<10.2f}% {r['pf']:<10.2f} ${r['gross_win']:<11.4f} ${r['gross_loss']:<11.4f} ${r['equity']:<14.4f} ${r['pnl']:<11.4f} {roi:<10.2f}% {r['fee_share']:<10.2f}%")

print("\n" + "=" * 100)
print("PER TRADE ANALYSIS")
print("=" * 100)
for starting_balance in STARTING_BALANCES:
    r = all_results[starting_balance]
    avg_win = r['gross_win']/r['wins'] if r['wins'] > 0 else 0
    avg_loss = r['gross_loss']/r['losses'] if r['losses'] > 0 else 0
    avg_pnl = r['pnl']/r['trades'] if r['trades'] > 0 else 0
    print(f"  Starting Balance ${starting_balance:.2f}: {r['trades']} trades, "
          f"Avg Win=${avg_win:.4f}, Avg Loss=${avg_loss:.4f}, Avg PnL/Trade=${avg_pnl:.4f}")
    print()

print("=" * 100)
