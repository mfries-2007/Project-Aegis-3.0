#!/usr/bin/env python3
"""
XRPQS 1h Backtest — Wider stops/targets, 25x leverage, $1 balance.
Target: 75% WR, $1->$5 in a week on XRPUSD 1h data.
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 1h-optimized parameters
os.environ["AEGIS_TS_DEVIATION_ENTRY"] = "0.003"
os.environ["AEGIS_TS_BS_MIN_PROB"] = "0.55"
os.environ["AEGIS_TS_MIN_CONFIDENCE"] = "50"
os.environ["AEGIS_TS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_TS_COOLDOWN_CANDLES"] = "3"
os.environ["AEGIS_TS_LEVERAGE"] = "25"
os.environ["AEGIS_TS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_TS_MIN_DATA_CANDLES"] = "200"
os.environ["AEGIS_TS_STOP_PCT"] = "0.015"
os.environ["AEGIS_TS_SL_R"] = "1.0"
os.environ["AEGIS_TS_MR_SPEED"] = "0.50"
os.environ["AEGIS_TS_TARGET_EXTENSION"] = "0.03"
os.environ["AEGIS_TS_MAX_CONSECUTIVE_LOSS"] = "5"
os.environ["AEGIS_TS_MAX_DAILY_LOSS_PCT"] = "0.15"
os.environ["AEGIS_TS_MAX_ADVERSE_HOLD_MINUTES"] = "240"
os.environ["AEGIS_TS_ADVERSE_DRIFT_PCT"] = "0.01"
os.environ["AEGIS_TS_KALMAN_PROCESS_NOISE"] = "1e-3"
os.environ["AEGIS_TS_KALMAN_MEASUREMENT_NOISE"] = "0.02"

import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
ts_mod.TS_KALMAN_PROCESS_NOISE = 1e-3
ts_mod.TS_KALMAN_MEASUREMENT_NOISE = 0.02

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]
LEVERAGE = 25.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.10

def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01

def size_position(balance, entry, stop):
    """Kelly sizing with margin cap and tier cap — same as strategy._lots_for_risk."""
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
    print(f"\n=== {symbol} 1h Trend Scalper ({len(candles)} candles) ===")
    print(f"Lot size: {spec.lot_size} {symbol.split('USD')[0]}, Leverage: {LEVERAGE}x")
    print(f"Params: dev=0.3% stop=1.5% target=3% conf=50 bs=0.55")

    strategy = XRPTrendScalper()
    equity = 1.0
    open_trade = None
    trades = []
    rejections = {}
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

        if not result.get("valid"):
            reason = result.get("reason", "unknown")
            gate = reason.split(":")[0] if ":" in reason else reason.split(" ")[0]
            rejections[gate] = rejections.get(gate, 0) + 1
            continue

        signals += 1

        if open_trade is not None:
            c = float(candles[i]["close"])
            hit = None
            if open_trade["side"] == "BUY":
                if c <= open_trade["stop"]:
                    hit = ("LOSS", c, "stop")
                elif c >= open_trade["target"]:
                    hit = ("WIN", c, "target")
            else:
                if c >= open_trade["stop"]:
                    hit = ("LOSS", c, "stop")
                elif c <= open_trade["target"]:
                    hit = ("WIN", c, "target")

            if hit:
                rtype, px, reason = hit
                ep = open_trade["entry"]
                lots = open_trade["lots"]
                pnl_per_lot_per_dollar = spec.lot_size * 1.0
                pnl = (px - ep) * lots * pnl_per_lot_per_dollar if open_trade["side"] == "BUY" else (ep - px) * lots * pnl_per_lot_per_dollar
                fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({
                    "side": open_trade["side"], "entry": ep, "exit": px,
                    "stop": open_trade["stop"], "target": open_trade["target"],
                    "result": rtype, "pnl": pnl - fee, "lots": lots,
                    "confidence": open_trade["confidence"],
                    "balance_after": equity,
                })
                open_trade = None
                continue

        if result.get("valid") and open_trade is None:
            ep = float(candles[i]["close"])
            sp = result["structural_sl"]
            tp = result["structural_tp"]
            conf = result["confidence"]

            lots = size_position(equity, ep, sp)

            liq_ok, _ = liquidation_guard(ep, sp, leverage=LEVERAGE, balance=equity, lots=lots)
            if not liq_ok:
                continue

            open_trade = {
                "side": result["side"], "entry": ep, "stop": sp, "target": tp,
                "lots": lots, "confidence": conf, "opened_at": i,
            }

    if open_trade is not None:
        px = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        pnl_per_lot_per_dollar = spec.lot_size * 1.0
        pnl = (px - ep) * lots * pnl_per_lot_per_dollar if open_trade["side"] == "BUY" else (ep - px) * lots * pnl_per_lot_per_dollar
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        equity += pnl - fee
        trades.append({
            "side": open_trade["side"], "entry": ep, "exit": px,
            "result": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee,
            "lots": lots, "confidence": open_trade["confidence"],
            "balance_after": equity,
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

    print(f"  Signals: {signals} / {len(candles)}")
    print(f"  Trades: {len(trades)}  Wins: {len(wins)}  Losses: {len(losses)}")
    print(f"  Win Rate: {wr:.1f}%  Profit Factor: {pf:.2f}")
    print(f"  Net PnL: ${gross:.6f}  Final Equity: ${equity:.6f}")
    print(f"  Max Drawdown: {max_dd:.2f}%  Return: {(equity-1)*100:.2f}%")
    print(f"  $1->$5: {'YES' if equity >= 5.0 else 'NO'}  75% WR: {'YES' if wr >= 75 else 'NO'}")
    print(f"  Rejections: {dict(list(sorted(rejections.items(), key=lambda x: -x[1]))[:5])}")
    for t in trades[:10]:
        print(f"  {t['side']} lots={t['lots']:.2f} {t['entry']:.4f}->{t['exit']:.4f} {t['result']} pnl=${t['pnl']:.6f}")
    return {"symbol": symbol, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "max_dd": max_dd}

results = []
results.append(run_symbol("XRPUSD", max_candles=5000))
results.append(run_symbol("ETHUSD", max_candles=5000))
results.append(run_symbol("DOGEUSD", max_candles=5000))

print("\n" + "=" * 60)
print("SUMMARY — XRPQS 1h Wider Stops/Targets")
print("=" * 60)
for r in results:
    print(f"  {r['symbol']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, DD={r['max_dd']:.2f}%")
