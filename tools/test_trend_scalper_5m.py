#!/usr/bin/env python3
"""
Test XRP Trend Scalper on ETHUSD 5m data — longer timeframe, more reliable trends.
"""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_TS_DEVIATION_ENTRY"] = "0.002"      # 0.2% deviation
os.environ["AEGIS_TS_BS_MIN_PROB"] = "0.45"
os.environ["AEGIS_TS_MIN_CONFIDENCE"] = "40"
os.environ["AEGIS_TS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_TS_COOLDOWN_CANDLES"] = "3"
os.environ["AEGIS_TS_LEVERAGE"] = "50"                # Lower leverage for 5m
os.environ["AEGIS_TS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_TS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_TS_STOP_PCT"] = "0.005"              # 0.5% stop (wider for 5m)
os.environ["AEGIS_TS_TREND_EXTENSION"] = "0.010"       # 1.0% target (R:R = 2)
os.environ["AEGIS_TS_MAX_CONSECUTIVE_LOSS"] = "5"
os.environ["AEGIS_TS_MAX_DAILY_LOSS_PCT"] = "0.15"

import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
ts_mod.TS_KALMAN_PROCESS_NOISE = 1e-3
ts_mod.TS_KALMAN_MEASUREMENT_NOISE = 0.02

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]

def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01

def run_symbol(symbol, timeframe="5m", max_candles=2000, leverage=50.0):
    os.environ["AEGIS_TS_LEVERAGE"] = str(leverage)
    path = f"data/candles/{symbol}/{timeframe}.json"
    if not os.path.exists(path):
        print(f"\n=== {symbol} {timeframe}: NO DATA FILE ===")
        return None
    with open(path) as f:
        data = json.load(f)
    if isinstance(data, dict):
        candles = data.get("candles", data)
    elif isinstance(data, list):
        candles = data
    else:
        candles = list(data)
    candles = candles[:max_candles]

    spec = get_spec(symbol)
    print(f"\n=== {symbol} {timeframe} Trend Scalper (first {max_candles} candles) ===")
    print(f"Lot size: {spec.lot_size}, Max leverage: {spec.max_leverage}x, Leverage used: {leverage}x")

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
                })
                open_trade = None
                continue

        if result.get("valid") and open_trade is None:
            ep = float(candles[i]["close"])
            sp = result["structural_sl"]
            tp = result["structural_tp"]
            lots = lots_for_balance(equity)
            conf = result["confidence"]

            liq_ok, _ = liquidation_guard(ep, sp, leverage=leverage, balance=equity, lots=lots)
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
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross = sum(t["pnl"] for t in trades)
    pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

    print(f"  Signals: {signals} / {len(candles)}")
    print(f"  Trades: {len(trades)}  WR: {wr:.1f}%  PF: {pf:.2f}")
    print(f"  Net PnL: ${gross:.6f}  Final EQ: ${equity:.6f}")
    print(f"  Rejections: {dict(list(sorted(rejections.items(), key=lambda x: -x[1]))[:5])}")
    for t in trades[:10]:
        print(f"  {t['side']} lots={t['lots']:.2f} {t['entry']:.4f}->{t['exit']:.4f} {t['result']} pnl=${t['pnl']:.6f}")
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity}

results = []
results.append(run_symbol("ETHUSD", "5m", max_candles=2000, leverage=50.0))
results.append(run_symbol("DOGEUSD", "5m", max_candles=2000, leverage=50.0))
results.append(run_symbol("XRPUSD", "5m", max_candles=2000, leverage=50.0))

print("\n=== SUMMARY (5m Trend Scalper) ===")
for r in results:
    if r:
        print(f"  {r['symbol']} {r['timeframe']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}")
