#!/usr/bin/env python3
"""
XRPQS on ETH/DOGE 1h — Test for $2+ gain from $1 starting balance.
Handles different lot sizes (ETH: 0.01, DOGE: 100) correctly.
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Parameters tuned for ETH/DOGE volatility
os.environ["AEGIS_TS_DEVIATION_ENTRY"] = "0.001"      # 0.1% deviation
os.environ["AEGIS_TS_BS_MIN_PROB"] = "0.45"
os.environ["AEGIS_TS_MIN_CONFIDENCE"] = "40"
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
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec, max_leverage

TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.10

def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01

def size_position(balance, entry, stop, symbol):
    spec = get_spec(symbol)
    lot_size = spec.lot_size
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return lot_size
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / stop_distance
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / entry
    lots = min(lots, max_lots_by_margin)
    lots = min(lots, lots_for_balance(balance))
    # Round to lot size granularity
    lots = max(lot_size, round(lots / lot_size) * lot_size)
    return lots

def run_symbol(symbol, timeframe="1h", max_candles=None):
    os.environ["AEGIS_TS_LEVERAGE"] = str(LEVERAGE)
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
    max_lev = spec.max_leverage
    
    print(f"\n=== {symbol} {timeframe} ({len(candles)} candles) ===")
    print(f"Lot size: {lot_size} {symbol.split('USD')[0]}, Max leverage: {max_lev}x, Used: {LEVERAGE}x")

    strategy = XRPTrendScalper()
    equity = 1.0
    open_trade = None
    trades = []
    signals = 0
    rejections = {}
    exit_reasons = {}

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
                "stop": open_trade["stop"], "target": open_trade["target"],
                "result": "WIN" if pnl - fee > 0 else "LOSS",
                "pnl": pnl - fee, "lots": lots,
                "confidence": open_trade["confidence"],
                "balance_after": equity,
                "exit_reason": exit_reason,
            })
            open_trade = None
            exit_reasons[exit_reason] = exit_reasons.get(exit_reason, 0) + 1
            continue

        if not result.get("valid"):
            reason = result.get("reason", "unknown")
            gate = reason.split(":")[0] if ":" in reason else reason.split(" ")[0]
            rejections[gate] = rejections.get(gate, 0) + 1
            continue

        signals += 1
        ep = float(candles[i]["close"])
        sp = result["structural_sl"]
        tp = result["structural_tp"]
        conf = result["confidence"]

        lots = size_position(equity, ep, sp, symbol)
        liq_ok, _ = liquidation_guard(ep, sp, leverage=LEVERAGE, balance=equity, lots=lots)
        if not liq_ok:
            continue

        open_trade = {
            "side": result["side"], "entry": ep, "stop": sp, "target": tp,
            "lots": lots, "confidence": conf, "opened_at": i,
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
            "stop": open_trade["stop"], "target": open_trade["target"],
            "result": "WIN" if pnl - fee > 0 else "LOSS",
            "pnl": pnl - fee, "lots": lots,
            "confidence": open_trade["confidence"],
            "balance_after": equity,
            "exit_reason": "end_of_data",
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross = sum(t["pnl"] for t in trades)
    pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

    peak = 1.0
    running = 1.0
    max_dd = 0.0
    for t in trades:
        running += t["pnl"]
        peak = max(peak, running)
        max_dd = max(max_dd, (peak - running) / peak * 100)

    print(f"  Signals: {signals}  Trades: {len(trades)}  W:{len(wins)} L:{len(losses)}")
    print(f"  WR: {wr:.1f}%  PF: {pf:.2f}  PnL: ${gross:.6f}  EQ: ${equity:.6f}")
    print(f"  MaxDD: {max_dd:.2f}%  $1->$2: {'YES' if equity>=2 else 'NO'}  75%WR: {'YES' if wr>=75 else 'NO'}")
    print(f"  Exit reasons: {exit_reasons}")
    print(f"  Rejections: {dict(list(sorted(rejections.items(), key=lambda x: -x[1]))[:4])}")
    for t in trades[:5]:
        print(f"  {t['side']} lots={t['lots']:.2f} {t['entry']:.4f}->{t['exit']:.4f} {t['result']} ({t.get('exit_reason','?')}) ${t['pnl']:.6f}")
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "max_dd": max_dd}

# Test ETH and DOGE on 1h
results = []
results.append(run_symbol("ETHUSD", "1h", max_candles=23691))
results.append(run_symbol("DOGEUSD", "1h", max_candles=15780))

print("\n" + "=" * 60)
print("SUMMARY — ETH/DOGE 1h at 100x Leverage")
print("=" * 60)
for r in results:
    print(f"  {r['symbol']} {r['timeframe']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, DD={r['max_dd']:.2f}%")
