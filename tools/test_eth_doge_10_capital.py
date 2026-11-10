#!/usr/bin/env python3
"""
$10 Capital Test — ETHUSD and DOGEUSD 1h parameter sweep.
Target: 2x equity + 80% WR + fee<12%.
"""
import os
import json
import sys
import importlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

STARTING_BALANCE = 10.0
TARGET_EQUITY = 20.0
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
    candles = candles[-max_candles:]

    spec = get_spec(symbol)
    lot_size = spec.lot_size

    import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
    for k, v in params.items():
        os.environ[k] = str(v)
    importlib.reload(ts_mod)
    from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper as TS

    strategy = TS()
    equity = STARTING_BALANCE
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
    fee_share = fee_total / total_move if total_move > 0 else 0

    return {
        "symbol": symbol, "timeframe": timeframe, "trades": len(trades),
        "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE,
        "fee_share": fee_share * 100, "signals": signals,
    }

param_sets = [
    {"name": "Conservative", "dev": "0.002", "bs": "0.55", "conf": "50", "stop": "0.015", "target": "0.03", "pn": "1e-3", "mn": "0.02"},
    {"name": "Moderate", "dev": "0.001", "bs": "0.50", "conf": "40", "stop": "0.008", "target": "0.016", "pn": "1e-3", "mn": "0.02"},
    {"name": "Aggressive", "dev": "0.0005", "bs": "0.45", "conf": "35", "stop": "0.005", "target": "0.01", "pn": "1e-4", "mn": "0.01"},
]

print("=" * 80)
print("$10 CAPITAL — ETHUSD and DOGEUSD Parameter Sweep")
print("Target: 2x equity ($20) + 80% WR + fee<12%")
print("=" * 80)

all_results = []

for symbol in ["ETHUSD", "DOGEUSD"]:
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
        r = run_symbol(symbol, "1h", 25000, params)
        meets_2x = r["equity"] >= TARGET_EQUITY
        meets_wr = r["wr"] >= 80.0
        meets_fee = r["fee_share"] <= 12.0
        all_ok = meets_2x and meets_wr and meets_fee
        
        print(f"  {symbol} [{ps['name']}]: {r['trades']} trades, WR={r['wr']:.1f}%, "
              f"PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, PnL=${r['pnl']:.4f}, "
              f"FeeShare={r['fee_share']:.1f}%, Signals={r['signals']}")
        print(f"    2x={'Y' if meets_2x else 'N'} 80%WR={'Y' if meets_wr else 'N'} "
              f"Fee<12%={'Y' if meets_fee else 'N'}  ALL={all_ok}")
        
        all_results.append((symbol, ps["name"], r))

print("\n" + "=" * 80)
print("SUMMARY — Best Results by Symbol")
print("=" * 80)

for symbol in ["ETHUSD", "DOGEUSD"]:
    symbol_results = [r for r in all_results if r[0] == symbol]
    best_eq = max(symbol_results, key=lambda x: x[2]["equity"])
    best_wr = max(symbol_results, key=lambda x: x[2]["wr"])
    print(f"\n{symbol}:")
    print(f"  Best Equity: ${best_eq[2]['equity']:.4f} ({best_eq[1]}) - {best_eq[2]['trades']} trades, WR={best_eq[2]['wr']:.1f}%")
    print(f"  Best WR: {best_wr[2]['wr']:.1f}% ({best_wr[1]}) - {best_wr[2]['trades']} trades, EQ=${best_wr[2]['equity']:.4f}")
    
    all_ok_count = sum(1 for r in symbol_results if r[2]["equity"] >= 20.0 and r[2]["wr"] >= 80.0 and r[2]["fee_share"] <= 12.0)
    print(f"  Combinations meeting ALL targets: {all_ok_count} / {len(symbol_results)}")
