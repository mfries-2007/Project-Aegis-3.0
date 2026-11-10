#!/usr/bin/env python3
"""
XRPQS on ETH/DOGE — Fixed lot sizing, multiple parameter sets.
Target: $2+ from $1 starting balance.
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.15

def size_position(balance, entry, stop, lot_size):
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return lot_size
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / stop_distance
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / entry
    lots = min(lots, max_lots_by_margin)
    # Round DOWN to lot granularity
    lots = max(lot_size, int(lots / lot_size) * lot_size)
    return lots

def run_symbol(symbol, timeframe="1h", max_candles=None, params=None):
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

    # Apply params as env vars
    for k, v in params.items():
        os.environ[k] = str(v)

    import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
    import importlib
    importlib.reload(ts_mod)
    from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper as TS

    strategy = TS()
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

        lots = size_position(equity, ep, sp, lot_size)
        liq_ok, _ = liquidation_guard(ep, sp, leverage=LEVERAGE, balance=equity, lots=lots, lot_size=lot_size)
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

    print(f"  {symbol} {timeframe}: {len(trades)} trades, WR={wr:.1f}%, PF={pf:.2f}, EQ=${equity:.6f}, MaxDD={max_dd:.2f}%, $1->$2: {'YES' if equity>=2 else 'NO'}")
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "max_dd": max_dd}

# Parameter sets to test
param_sets = [
    # Set 1: Conservative, wider stops
    {
        "AEGIS_TS_DEVIATION_ENTRY": "0.001",
        "AEGIS_TS_BS_MIN_PROB": "0.45",
        "AEGIS_TS_MIN_CONFIDENCE": "40",
        "AEGIS_TS_MERTON_MAX_RISK": "100",
        "AEGIS_TS_COOLDOWN_CANDLES": "1",
        "AEGIS_TS_STOP_PCT": "0.008",
        "AEGIS_TS_SL_R": "1.0",
        "AEGIS_TS_TARGET_EXTENSION": "0.016",
        "AEGIS_TS_KALMAN_PROCESS_NOISE": "1e-4",
        "AEGIS_TS_KALMAN_MEASUREMENT_NOISE": "0.01",
    },
    # Set 2: More aggressive, tighter stops
    {
        "AEGIS_TS_DEVIATION_ENTRY": "0.0005",
        "AEGIS_TS_BS_MIN_PROB": "0.40",
        "AEGIS_TS_MIN_CONFIDENCE": "35",
        "AEGIS_TS_MERTON_MAX_RISK": "100",
        "AEGIS_TS_COOLDOWN_CANDLES": "1",
        "AEGIS_TS_STOP_PCT": "0.005",
        "AEGIS_TS_SL_R": "1.0",
        "AEGIS_TS_TARGET_EXTENSION": "0.01",
        "AEGIS_TS_KALMAN_PROCESS_NOISE": "1e-4",
        "AEGIS_TS_KALMAN_MEASUREMENT_NOISE": "0.01",
    },
    # Set 3: Wide targets for big moves
    {
        "AEGIS_TS_DEVIATION_ENTRY": "0.002",
        "AEGIS_TS_BS_MIN_PROB": "0.50",
        "AEGIS_TS_MIN_CONFIDENCE": "50",
        "AEGIS_TS_MERTON_MAX_RISK": "100",
        "AEGIS_TS_COOLDOWN_CANDLES": "2",
        "AEGIS_TS_STOP_PCT": "0.01",
        "AEGIS_TS_SL_R": "1.0",
        "AEGIS_TS_TARGET_EXTENSION": "0.03",
        "AEGIS_TS_KALMAN_PROCESS_NOISE": "1e-3",
        "AEGIS_TS_KALMAN_MEASUREMENT_NOISE": "0.02",
    },
]

print("=" * 70)
print("TESTING ETH/DOGE ON 1H DATA — TARGET: $2+ FROM $1")
print("=" * 70)

all_results = []
for pi, params in enumerate(param_sets):
    print(f"\n--- Parameter Set {pi+1} ---")
    print(f"  dev={params['AEGIS_TS_DEVIATION_ENTRY']} bs={params['AEGIS_TS_BS_MIN_PROB']} "
          f"conf={params['AEGIS_TS_MIN_CONFIDENCE']} stop={params['AEGIS_TS_STOP_PCT']} "
          f"target={params['AEGIS_TS_TARGET_EXTENSION']} lev=100x")
    
    for symbol in ["ETHUSD", "DOGEUSD"]:
        r = run_symbol(symbol, "1h", max_candles=None, params=params)
        all_results.append(r)

print("\n" + "=" * 70)
print("BEST RESULTS (by final equity)")
print("=" * 70)
all_results.sort(key=lambda r: r["equity"], reverse=True)
for r in all_results[:5]:
    print(f"  {r['symbol']} {r['timeframe']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.6f}, DD={r['max_dd']:.2f}%, $1->$2: {'YES' if r['equity']>=2 else 'NO'}")
