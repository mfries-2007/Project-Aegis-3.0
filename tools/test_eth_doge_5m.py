#!/usr/bin/env python3
"""
XRPQS on ETH/DOGE — Fixed lot sizing, 5m timeframe (4x more data than 1h).
Target: $2+ from $1 starting balance.
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Aggressive but safe parameters for volatile coins
os.environ["AEGIS_TS_DEVIATION_ENTRY"] = "0.002"      # 0.2% deviation
os.environ["AEGIS_TS_BS_MIN_PROB"] = "0.50"
os.environ["AEGIS_TS_MIN_CONFIDENCE"] = "45"
os.environ["AEGIS_TS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_TS_COOLDOWN_CANDLES"] = "2"
os.environ["AEGIS_TS_LEVERAGE"] = "50"                # 50x (safer than 100x)
os.environ["AEGIS_TS_MAX_RISK_PER_TRADE"] = "0.15"    # 15% risk per trade
os.environ["AEGIS_TS_MIN_DATA_CANDLES"] = "100"
os.environ["AEGIS_TS_STOP_PCT"] = "0.008"             # 0.8% stop
os.environ["AEGIS_TS_SL_R"] = "1.0"
os.environ["AEGIS_TS_MR_SPEED"] = "0.50"
os.environ["AEGIS_TS_TARGET_EXTENSION"] = "0.016"     # 1.6% target (R:R=2)
os.environ["AEGIS_TS_MAX_CONSECUTIVE_LOSS"] = "5"
os.environ["AEGIS_TS_MAX_DAILY_LOSS_PCT"] = "0.20"
os.environ["AEGIS_TS_MAX_ADVERSE_HOLD_MINUTES"] = "240"
os.environ["AEGIS_TS_ADVERSE_DRIFT_PCT"] = "0.01"
os.environ["AEGIS_TS_KALMAN_PROCESS_NOISE"] = "1e-4"
os.environ["AEGIS_TS_KALMAN_MEASUREMENT_NOISE"] = "0.01"

import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
ts_mod.TS_KALMAN_PROCESS_NOISE = 1e-4
ts_mod.TS_KALMAN_MEASUREMENT_NOISE = 0.01

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

LEVERAGE = 50.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.15

def size_position(balance, entry, stop, lot_size):
    """Position sizing with margin cap and lot granularity."""
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return lot_size
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / stop_distance
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / entry
    lots = min(lots, max_lots_by_margin)
    # Round DOWN to lot granularity (can't trade fractional lots below lot_size)
    lots = max(lot_size, int(lots / lot_size) * lot_size)
    return lots

def run_symbol(symbol, timeframe="5m", max_candles=None):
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
    print(f"Lot: {lot_size} {symbol.split('USD')[0]}, MaxLev: {max_lev}x, Used: {LEVERAGE}x")
    print(f"Params: dev=0.2% stop=0.8% target=1.6% conf=45 bs=0.50 lev=50x")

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

        lots = size_position(equity, ep, sp, lot_size)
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
    for t in trades[:8]:
        print(f"  {t['side']} lots={t['lots']:.0f} {t['entry']:.4f}->{t['exit']:.4f} {t['result']} ({t.get('exit_reason','?')}) ${t['pnl']:.6f}")
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "max_dd": max_dd}

results = []
results.append(run_symbol("ETHUSD", "5m", max_candles=50000))
results.append(run_symbol("DOGEUSD", "5m", max_candles=50000))

print("\n" + "=" * 60)
print("SUMMARY — ETH/DOGE 5m at 50x Leverage")
print("=" * 60)
for r in results:
    print(f"  {r['symbol']} {r['timeframe']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, DD={r['max_dd']:.2f}%")
