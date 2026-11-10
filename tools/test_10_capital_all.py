#!/usr/bin/env python3
"""
$10 Capital Test Harness — Test all symbols/timeframes for 80% WR + 2x equity + fee<12%.
"""
import os
import json
import sys
import importlib
from itertools import product

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

STARTING_BALANCE = 10.0
TARGET_EQUITY = 20.0
TARGET_WR = 80.0
MAX_FEE_SHARE = 0.12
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
    if not os.path.exists(path):
        return None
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
    rejections = {}
    exit_reasons = {}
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
                "stop": open_trade["stop"], "target": open_trade["target"],
                "result": "WIN" if pnl - fee > 0 else "LOSS",
                "pnl": pnl - fee, "lots": lots,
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
            "exit_reason": "end_of_data",
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    pf = gross_win / gross_loss if gross_loss > 0 else float("inf")
    
    # Fee share: fees as % of (gross_win + gross_loss)
    total_move = gross_win + gross_loss
    fee_share = fee_total / total_move if total_move > 0 else 0

    return {
        "symbol": symbol, "timeframe": timeframe, "trades": len(trades),
        "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE,
        "fee_share": fee_share * 100, "signals": signals,
        "meets_2x": equity >= TARGET_EQUITY,
        "meets_wr": wr >= TARGET_WR,
        "meets_fee": fee_share <= MAX_FEE_SHARE,
    }

# Test configurations - focus on best performing symbols/timeframes
test_matrix = [
    # (symbol, timeframe, max_candles)
    ("XRPUSD", "1h", 15780),
    ("XRPUSD", "15m", 5799),
    ("ETHUSD", "1h", 23691),
    ("ETHUSD", "5m", 217),  # very few 5m candles
    ("DOGEUSD", "1h", 15780),
    ("DOGEUSD", "5m", 50000),
    ("SOLUSD", "1h", 15780),
    ("BTCUSD", "1h", 23810),
    ("PAXGUSD", "1h", 17335),
]

param_sets = [
    # Conservative: wider stops, higher BS floor
    {
        "name": "Conservative",
        "dev": "0.002", "bs": "0.55", "conf": "50", "stop": "0.015", "target": "0.03",
        "pn": "1e-3", "mn": "0.02",
    },
    # Moderate
    {
        "name": "Moderate",
        "dev": "0.001", "bs": "0.50", "conf": "40", "stop": "0.008", "target": "0.016",
        "pn": "1e-3", "mn": "0.02",
    },
    # Aggressive: tighter stops, lower BS floor
    {
        "name": "Aggressive",
        "dev": "0.0005", "bs": "0.45", "conf": "35", "stop": "0.005", "target": "0.01",
        "pn": "1e-4", "mn": "0.01",
    },
    # Very tight stops for scalping
    {
        "name": "Scalp",
        "dev": "0.0003", "bs": "0.40", "conf": "30", "stop": "0.003", "target": "0.006",
        "pn": "1e-4", "mn": "0.01",
    },
]

print("=" * 80)
print("$10 CAPITAL TEST — All Symbols/Timeframes — Target: 2x equity + 80% WR + fee<12%")
print("=" * 80)

all_results = []
for sym, tf, max_c in test_matrix:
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
        r = run_symbol(sym, tf, max_c, params)
        if r is None:
            continue
        r["params_name"] = ps["name"]
        all_results.append(r)
        meets_all = r["meets_2x"] and r["meets_wr"] and r["meets_fee"]
        flag = " ✅ ALL MET" if meets_all else ""
        print(f"  {sym} {tf} [{ps['name']}]: {r['trades']} trades, WR={r['wr']:.1f}%, "
              f"PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, FeeShare={r['fee_share']:.1f}%, "
              f"2x={'Y' if r['meets_2x'] else 'N'} WR={'Y' if r['meets_wr'] else 'N'} Fee={'Y' if r['meets_fee'] else 'N'}{flag}")

print("\n" + "=" * 80)
print("RESULTS MEETING ALL 3 TARGETS (2x equity + 80% WR + fee<12%)")
print("=" * 80)
all_met = [r for r in all_results if r["meets_2x"] and r["meets_wr"] and r["meets_fee"]]
if all_met:
    for r in all_met:
        print(f"  ✅ {r['symbol']} {r['timeframe']}: {r['trades']} trades, WR={r['wr']:.1f}%, "
              f"PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, FeeShare={r['fee_share']:.1f}%")
else:
    print("  NONE — No combination meets all 3 targets")

print("\n" + "=" * 80)
print("BEST EQUITY RESULTS (top 5)")
print("=" * 80)
all_results.sort(key=lambda r: -r["equity"])
for r in all_results[:5]:
    print(f"  {r['symbol']} {r['timeframe']} [{r.get('params_name','?')}] {r['trades']} trades, "
          f"WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, "
          f"FeeShare={r['fee_share']:.1f}%")

print("\n" + "=" * 80)
print("BEST WR RESULTS (top 5)")
print("=" * 80)
all_results.sort(key=lambda r: -r["wr"])
for r in all_results[:5]:
    print(f"  {r['symbol']} {r['timeframe']}: {r['trades']} trades, WR={r['wr']:.1f}%, "
          f"PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, FeeShare={r['fee_share']:.1f}%")
