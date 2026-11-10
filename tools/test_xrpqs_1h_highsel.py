#!/usr/bin/env python3
"""
XRPQS 1h High-Selectivity Test — Maximize WR by using very tight gates.
If even the most selective params can't hit 75% WR with positive expectancy,
then $1->$5 is mathematically impossible on this data.
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_TS_DEVIATION_ENTRY"] = "0.005"     # 0.5% deviation (very selective)
os.environ["AEGIS_TS_BS_MIN_PROB"] = "0.70"           # Very high BS floor
os.environ["AEGIS_TS_MIN_CONFIDENCE"] = "80"          # Very high confidence
os.environ["AEGIS_TS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_TS_COOLDOWN_CANDLES"] = "1"
os.environ["AEGIS_TS_LEVERAGE"] = "100"
os.environ["AEGIS_TS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_TS_MIN_DATA_CANDLES"] = "100"
os.environ["AEGIS_TS_STOP_PCT"] = "0.005"             # 0.5% stop
os.environ["AEGIS_TS_SL_R"] = "1.0"
os.environ["AEGIS_TS_MR_SPEED"] = "0.50"
os.environ["AEGIS_TS_TARGET_EXTENSION"] = "0.01"      # 1% target
os.environ["AEGIS_TS_MAX_CONSECUTIVE_LOSS"] = "5"
os.environ["AEGIS_TS_MAX_DAILY_LOSS_PCT"] = "0.15"
os.environ["AEGIS_TS_MAX_ADVERSE_HOLD_MINUTES"] = "480"
os.environ["AEGIS_TS_ADVERSE_DRIFT_PCT"] = "0.005"
os.environ["AEGIS_TS_KALMAN_PROCESS_NOISE"] = "1e-4"
os.environ["AEGIS_TS_KALMAN_MEASUREMENT_NOISE"] = "0.01"

import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
ts_mod.TS_KALMAN_PROCESS_NOISE = 1e-4
ts_mod.TS_KALMAN_MEASUREMENT_NOISE = 0.01

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.10

def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01

def size_position(balance, entry, stop):
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return 0.01
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / stop_distance
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / entry
    lots = min(lots, max_lots_by_margin)
    lots = min(lots, lots_for_balance(balance))
    return max(0.01, min(lots, 50.0))

def run_symbol(symbol, max_candles=None):
    path = f"data/candles/{symbol}/1h.json"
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
    print(f"\n=== {symbol} 1h High-Selectivity ({len(candles)} candles) ===")

    strategy = XRPTrendScalper()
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
            pnl_per_lot = spec.lot_size * 1.0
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
                "exit_reason": exit_reason,
            })
            open_trade = None
            continue

        if not result.get("valid"):
            continue

        signals += 1
        ep = float(candles[i]["close"])
        sp = result["structural_sl"]
        tp = result["structural_tp"]

        lots = size_position(equity, ep, sp)
        liq_ok, _ = liquidation_guard(ep, sp, leverage=LEVERAGE, balance=equity, lots=lots)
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
        pnl_per_lot = spec.lot_size * 1.0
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

    print(f"  Signals: {signals}  Trades: {len(trades)}  W:{len(wins)} L:{len(losses)}")
    print(f"  WR: {wr:.1f}%  PF: {pf:.2f}  PnL: ${gross:.6f}  EQ: ${equity:.6f}")
    return {"symbol": symbol, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity}

results = []
results.append(run_symbol("XRPUSD", max_candles=15780))

print("\n" + "=" * 50)
print("HIGH-SELECTIVITY RESULT (max achievable WR)")
print("=" * 50)
for r in results:
    print(f"  {r['symbol']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}")
    print(f"  75% WR achieved: {'YES' if r['wr'] >= 75 else 'NO'}")
