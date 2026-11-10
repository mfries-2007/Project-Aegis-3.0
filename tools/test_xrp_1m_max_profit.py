#!/usr/bin/env python3
"""
XRPUSD 1m - Maximum Profit Sweep - $5 Capital
Complete standalone script - no external dependencies except json
"""
import json
import os
import math

sys_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, sys.path)

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

STARTING_BALANCE = 5.0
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

def run_symbol(symbol, timeframe, max_candles, params):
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
    importlib.reload(ts_mod)
    from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper as TS

    strategy = TS()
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
            "signals": signals}

param_sets = [
    {"name": "Aggressive1", "dev": "0.0002", "bs": "0.40", "conf": "30", "stop": "0.003", "target": "0.004", "pn": "1e-4", "mn": "0.01"},
    {"name": "Aggressive2", "dev": "0.0003", "bs": "0.45", "conf": "35", "stop": "0.004", "target": "0.006", "pn": "1e-4", "mn": "0.01"},
    {"name": "Aggressive3", "dev": "0.0005", "bs": "0.50", "conf": "40", "stop": "0.005", "target": "0.008", "pn": "1e-4", "mn": "0.01"},
    {"name": "Aggressive4", "dev": "0.0005", "bs": "0.45", "conf": "35", "stop": "0.004", "target": "0.006", "pn": "1e-4", "mn": "0.01"},
    {"name": "Wide1", "dev": "0.001", "bs": "0.50", "conf": "40", "stop": "0.008", "target": "0.010", "pn": "1e-3", "mn": "0.02"},
    {"name": "Wide2", "dev": "0.002", "bs": "0.50", "conf": "40", "stop": "0.010", "target": "0.015", "pn": "1e-3", "mn": "0.02"},
    {"name": "Wide3", "dev": "0.002", "bs": "0.45", "conf": "35", "stop": "0.010", "target": "0.015", "pn": "1e-3", "mn": "0.02"},
    {"name": "TightStop1", "dev": "0.0002", "bs": "0.45", "conf": "35", "stop": "0.003", "target": "0.005", "pn": "1e-4", "mn": "0.01"},
    {"name": "TightStop2", "dev": "0.0005", "bs": "0.45", "conf": "35", "stop": "0.003", "target": "0.005", "pn": "1e-4", "mn": "0.01"},
]

print("=" * 90)
print("XRPUSD 1m - MAXIMUM PROFIT SWEEP - $5 Capital")
print("=" * 90)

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
        "QS_KALMAN_PROCESS_NOISE": ps["pn"],
        "QS_KALMAN_MEASUREMENT_NOISE": ps["mn"],
    }
    r = run_symbol("XRPUSD", "1m", 1129, params)
    all_results.append(r)
    print(f"  {ps['name']}: {r['trades']:3d} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}, Signals={r['signals']:5d}")

print("\n" + "=" * 90)
print("TOP 10 BY EQUITY")
print("=" * 90)
all_results.sort(key=lambda r: -r["equity"])
for r in all_results[:10]:
    print(f"  {r['symbol']} {r['timeframe']} [{r['params_name']}: {r['trades']:3d} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:8.4f}, PnL=${r['pnl']:8.4f}")
