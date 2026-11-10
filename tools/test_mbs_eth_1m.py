#!/usr/bin/env python3
"""
MBS — ETHUSD 1m — $10 Capital — Most data available
"""
import os
import json
import sys
import importlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.momentum_breakout_scalper import MomentumBreakoutScalper
from strategy.xrp_scalp.filters import liquidation_guard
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

    import strategy.xrp_scalp.momentum_breakout_scalper as mbs_mod
    for k, v in params.items():
        os.environ[k] = str(v)
    importlib.reload(mbs_mod)
    from strategy.xrp_scalp.momentum_breakout_scalper import MomentumBreakoutScalper as MBS

    strategy = MBS()
    equity = STARTING_BALANCE
    open_trade = None
    trades = []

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
            "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE}

param_sets = [
    {"name": "Tiny", "target": "0.002", "stop": "0.005", "conf": "30", "lookback": "10"},
    {"name": "Small", "target": "0.003", "stop": "0.008", "conf": "35", "lookback": "15"},
    {"name": "Med", "target": "0.005", "stop": "0.01", "conf": "40", "lookback": "20"},
    {"name": "Wide", "target": "0.01", "stop": "0.015", "conf": "50", "lookback": "30"},
]

print("=" * 80)
print("MBS — ETHUSD 1m — $10 Capital — 192K candles")
print("Target: $15 equity + 80% WR + fee < 12%")
print("=" * 80)

best_eq = 0
best_wr = 0

for ps in param_sets:
    params = {
        "AEGIS_MBS_TREND_EMA_PERIOD": "50",
        "AEGIS_MBS_BREAKOUT_LOOKBACK": ps["lookback"],
        "AEGIS_MBS_BREAKOUT_BUFFER": "0.0002",
        "AEGIS_MBS_TARGET_PCT": ps["target"],
        "AEGIS_MBS_STOP_PCT": ps["stop"],
        "AEGIS_MBS_MAX_HOLD_MINUTES": "45",
        "AEGIS_MBS_MIN_CONFIDENCE": ps["conf"],
        "AEGIS_MBS_MAX_RISK_PER_TRADE": "0.20",
        "AEGIS_MBS_LEVERAGE": "100",
        "AEGIS_MBS_MAX_LOTS": "200",
        "AEGIS_MBS_MIN_LOTS": "0.01",
        "AEGIS_MBS_MARGIN_CAP": "0.25",
        "AEGIS_MBS_MAKER_FEE_RATE": "0.0002",
        "AEGIS_MBS_COOLDOWN_CANDLES": "1",
        "AEGIS_MBS_MIN_DATA_CANDLES": "100",
        "AEGIS_MBS_MAX_CONSECUTIVE_LOSS": "5",
        "AEGIS_MBS_MAX_DAILY_LOSS_PCT": "0.20",
    }
    r = run_symbol("ETHUSD", "1m", 50000, params)
    meets_15 = r["equity"] >= 15.0
    meets_wr = r["wr"] >= 80.0
    print(f"  {ps['name']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, "
          f"EQ=${r['equity']:.4f}, PnL=${r['pnl']:.4f}, "
          f"$15={'Y' if meets_15 else 'N'} 80%WR={'Y' if meets_wr else 'N'}")
    if r["equity"] > best_eq:
        best_eq = r["equity"]
    if r["wr"] > best_wr:
        best_wr = r["wr"]

print(f"\nBest Equity: ${best_eq:.4f}")
print(f"Best WR: {best_wr:.1f}%")
