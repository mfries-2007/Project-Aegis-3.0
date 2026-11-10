#!/usr/bin/env python3
"""
XRPQS on DOGEUSD 5m — Fixed lot sizing, broad parameter sweep.
Target: $2+ from $1 starting balance.
DOGE: lot_size=100 DOGE, at ~$0.25 = $25 notional/lot, 100x leverage = $0.25 margin/lot.
With $1 balance and 25% margin cap ($0.25), exactly 1 lot fits initially.
"""
import os
import json
import sys
import importlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.20  # Higher risk % to allow more lots

def size_position(balance, entry, stop, lot_size):
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return lot_size
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / stop_distance
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / entry
    lots = min(lots, max_lots_by_margin)
    # Round DOWN to whole lots (minimum 1 lot)
    lots = max(1, int(lots))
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
    if max_candles:
        candles = candles[-max_candles:]

    spec = get_spec(symbol)
    lot_size = spec.lot_size

    # Apply params
    import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
    importlib.reload(ts_mod)
    from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper as TS

    for k, v in params.items():
        os.environ[k] = str(v)
    importlib.reload(ts_mod)
    from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper as TS2

    strategy = TS2()
    equity = 1.0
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
            if side == "BUY":
                pnl = (c - ep) * lots * pnl_per_lot
            else:
                pnl = (ep - c) * lots * pnl_per_lot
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

        open_trade = {
            "side": result["side"], "entry": ep, "stop": sp, "target": tp,
            "lots": lots, "opened_at": i,
        }

    if open_trade is not None:
        c = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        pnl_per_lot = lot_size * 1.0
        if side == "BUY":
            pnl = (c - ep) * lots * pnl_per_lot
        else:
            pnl = (ep - c) * lots * pnl_per_lot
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
    gross = sum(t["pnl"] for t in trades)
    pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "signals": signals}

# Test DOGEUSD 5m with different parameter sets
param_sets = [
    {"name": "Conservative", "dev": "0.002", "bs": "0.45", "conf": "40", "stop": "0.01", "target": "0.02", "pn": "1e-3", "mn": "0.02"},
    {"name": "Aggressive", "dev": "0.0005", "bs": "0.40", "conf": "30", "stop": "0.005", "target": "0.01", "pn": "1e-4", "mn": "0.01"},
    {"name": "WideTarget", "dev": "0.001", "bs": "0.45", "conf": "40", "stop": "0.008", "target": "0.04", "pn": "1e-3", "mn": "0.02"},
]

print("=" * 70)
print("DOGEUSD 5M — TARGET: $2+ FROM $1")
print("=" * 70)

best_eq = 0
best_result = None

for ps in param_sets:
    params = {
        "AEGIS_TS_DEVIATION_ENTRY": ps["dev"],
        "AEGIS_TS_BS_MIN_PROB": ps["bs"],
        "AEGIS_TS_MIN_CONFIDENCE": ps["conf"],
        "AEGIS_TS_MERTON_MAX_RISK": "100",
        "AEGIS_TS_COOLDOWN_CANDLES": "1",
        "AEGIS_TS_LEVERAGE": "100",
        "AEGIS_TS_MAX_RISK_PER_TRADE": "0.20",
        "AEGIS_TS_MIN_DATA_CANDLES": "100",
        "AEGIS_TS_STOP_PCT": ps["stop"],
        "AEGIS_TS_SL_R": "1.0",
        "AEGIS_TS_MR_SPEED": "0.50",
        "AEGIS_TS_TARGET_EXTENSION": ps["target"],
        "AEGIS_TS_MAX_CONSECUTIVE_LOSS": "5",
        "AEGIS_TS_MAX_DAILY_LOSS_PCT": "0.20",
        "AEGIS_TS_MAX_ADVERSE_HOLD_MINUTES": "240",
        "AEGIS_TS_ADVERSE_DRIFT_PCT": "0.01",
        "AEGIS_TS_KALMAN_PROCESS_NOISE": ps["pn"],
        "AEGIS_TS_KALMAN_MEASUREMENT_NOISE": ps["mn"],
    }
    r = run_symbol("DOGEUSD", "5m", max_candles=50000, params=params)
    print(f"  {ps['name']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.6f}, signals={r['signals']}")
    if r["equity"] > best_eq:
        best_eq = r["equity"]
        best_result = r

print(f"\nBEST: {best_result['symbol']} {best_result['timeframe']}: {best_result['trades']} trades, WR={best_result['wr']:.1f}%, PF={best_result['pf']:.2f}, EQ=${best_result['equity']:.6f}")
print(f"$1->$2: {'YES' if best_result['equity'] >= 2 else 'NO'}")
