#!/usr/bin/env python3
"""
Real-money backtest harness for XRPQuantumScalper (XRPQS) on XRPUSD 1m.

Loads data/candles/XRPUSD/1m.json, steps candle-by-candle through
XRPQuantumScalper.evaluate(), simulates stepwise-lot trades compounding from
$1.00 toward the $5.00 target, charges maker entry (0.02% + 18% GST) with
free exits (Scalper Offer), tracks drawdown, and sweeps parameter combos.
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
import strategy.xrp_scalp.xrp_quantum_scalp as qs_mod
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER
from strategy.xrp_scalp.filters import liquidation_guard

DATA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "candles", "XRPUSD", "1m.json",
)
STARTING_BALANCE = 1.0
TARGET_BALANCE = 5.0
REGIME = "RANGING"
SYMBOL = "XRPUSD"
MAKER_FEE_WITH_GST = MAKER_FEE_RATE * FEE_GST_MULTIPLIER

# balance floor -> lots (stepwise tier caps; $5.00+ = stop / target reached)
TIER_LOTS = [
    (4.0, 50.0),
    (3.0, 40.0),
    (2.0, 20.0),
    (1.0, 10.0),
]


def tier_lots(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01


def load_candles(path):
    with open(path, "r") as f:
        data = json.load(f)
    if isinstance(data, dict):
        for key in ("candles", "data", "ohlcv", "candles_1m"):
            if key in data and isinstance(data[key], list):
                return data[key]
        first = next(iter(data.values()), None)
        if isinstance(first, list):
            return first
    if isinstance(data, list):
        return data
    return list(data)


def apply_params(params):
    qs_mod.QS_DEVIATION_ENTRY = params["QS_DEVIATION_ENTRY"]
    qs_mod.QS_BS_MIN_PROB = params["QS_BS_MIN_PROB"]
    qs_mod.QS_STOP_PCT = params["QS_STOP_PCT"]
    qs_mod.QS_MIN_CONFIDENCE = int(params["QS_MIN_CONFIDENCE"])
    qs_mod.QS_MERTON_MAX_RISK = 100.0
    qs_mod.QS_MAX_RISK_PER_TRADE = 0.10
    qs_mod.QS_LEVERAGE = 100.0
    qs_mod.QS_MAX_HOLD_MINUTES = 60
    qs_mod.QS_MIN_DATA_CANDLES = 60
    qs_mod.QS_COOLDOWN_CANDLES = 5


def fmt_time(ts):
    if ts is None:
        return "not reached"
    return datetime.datetime.fromtimestamp(int(ts), datetime.UTC).strftime("%m-%d %H:%M UTC")


def run_backtest(candles, params):
    apply_params(params)
    strategy = XRPQuantumScalper()
    equity = STARTING_BALANCE
    peak = STARTING_BALANCE
    max_dd = 0.0
    open_trade = None
    trades = []
    fee_total = 0.0
    gross_total = 0.0
    first_time = None
    last_time = None
    threshold_time = {2.0: None, 3.0: None, 4.0: None, 5.0: None}
    target_reached = False

    def record_thresholds(ctime):
        for level in (2.0, 3.0, 4.0, 5.0):
            if threshold_time[level] is None and equity >= level:
                threshold_time[level] = ctime

    for i, candle in enumerate(candles):
        close = float(candle["close"])
        high = float(candle.get("high", close) or close)
        low = float(candle.get("low", close) or close)
        ctime = int(candle.get("time", i))
        if first_time is None:
            first_time = ctime
        last_time = ctime

        if open_trade is not None:
            exit_info = None
            side = open_trade["side"]
            if side == "BUY":
                if low <= open_trade["stop"]:
                    exit_info = ("stop", open_trade["stop"])
                elif high >= open_trade["target"]:
                    exit_info = ("target", open_trade["target"])
            else:
                if high >= open_trade["stop"]:
                    exit_info = ("stop", open_trade["stop"])
                elif low <= open_trade["target"]:
                    exit_info = ("target", open_trade["target"])

            if exit_info is not None:
                reason, exit_price = exit_info
                entry = open_trade["entry"]
                lots = open_trade["lots"]
                side = open_trade["side"]
                gross = (exit_price - entry) * lots if side == "BUY" else (entry - exit_price) * lots
                fee = entry * lots * MAKER_FEE_WITH_GST
                net = gross - fee
                fee_total += fee
                gross_total += gross
                equity += net
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak * 100.0 if peak > 0 else 0.0)
                trades.append({
                    "side": side, "entry": entry, "exit": exit_price,
                    "stop": open_trade["stop"], "target": open_trade["target"],
                    "result": "WIN" if net > 0 else "LOSS", "reason": reason,
                    "pnl": net, "gross": gross, "fee": fee, "lots": lots,
                    "bars_held": i - open_trade["opened_at_index"], "time": ctime,
                })
                open_trade = None
                record_thresholds(ctime)
                if equity >= TARGET_BALANCE:
                    target_reached = True
                    break
                continue

        if open_trade is None:
            analysis = {
                "candles": candles[: i + 1],
                "indicators": {},
                "regime": REGIME,
                "balance": equity,
                "symbol": SYMBOL,
            }
            result = strategy.evaluate(analysis)
            strategy._open_trade = None
            if result and result.get("valid"):
                side = result["side"]
                entry = float(result.get("rest_level") or close)
                stop = float(result["structural_sl"])
                target = float(result["structural_tp"])
                lots = min(float(result.get("lots", 0.0) or 0.0), tier_lots(equity))
                if lots <= 0 or stop <= 0 or target <= 0:
                    continue
                liq_ok, _ = liquidation_guard(
                    entry, stop, leverage=100.0, balance=equity, lots=lots)
                if not liq_ok:
                    continue
                open_trade = {
                    "side": side, "entry": entry, "stop": stop, "target": target,
                    "lots": lots, "opened_at": ctime, "opened_at_index": i,
                }

    if open_trade is not None and not target_reached:
        close = float(candles[-1]["close"])
        entry = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        stop = open_trade["stop"]
        gross = (close - entry) * lots if side == "BUY" else (entry - close) * lots
        fee = entry * lots * MAKER_FEE_WITH_GST
        net = gross - fee
        fee_total += fee
        gross_total += gross
        equity += net
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak * 100.0 if peak > 0 else 0.0)
        trades.append({
            "side": side, "entry": entry, "exit": close, "stop": stop,
            "target": open_trade["target"], "result": "WIN" if net > 0 else "LOSS",
            "reason": "end_of_data", "pnl": net, "gross": gross, "fee": fee,
            "lots": lots,
            "bars_held": len(candles) - 1 - open_trade["opened_at_index"],
            "time": int(candles[-1].get("time", len(candles) - 1)),
        })
        record_thresholds(int(candles[-1].get("time", len(candles) - 1)))

    n = len(trades)
    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = (len(wins) / n * 100.0) if n else 0.0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0)
    net_pnl = equity - STARTING_BALANCE
    span_hours = (last_time - first_time) / 3600.0 if last_time and last_time > first_time else 0.0
    trades_per_hour = (n / span_hours) if span_hours > 0 else 0.0

    tiers_reached = [
        (level, threshold_time[level]) for level in (2.0, 3.0, 4.0, 5.0)
        if threshold_time[level] is not None
    ]

    return {
        "params": params, "n": n, "wins": len(wins), "losses": len(losses),
        "wr": wr, "gross_win": gross_win, "gross_loss": gross_loss, "pf": pf,
        "gross_total": gross_total, "net_pnl": net_pnl, "final_equity": equity,
        "max_dd": max_dd, "fee_total": fee_total, "trades_per_hour": trades_per_hour,
        "span_hours": span_hours, "threshold_time": threshold_time,
        "tiers_reached": tiers_reached, "target_reached": target_reached,
        "trades": trades,
    }


def fmt_pf(v):
    return "inf" if v == float("inf") else f"{v:.2f}"


def tiers_str(m):
    parts = []
    for level in (2.0, 3.0, 4.0, 5.0):
        t = m["threshold_time"][level]
        parts.append(f"${level:g} @ {fmt_time(t)}" if t is not None else f"${level:g} not reached")
    return "  ".join(parts)


def print_combo(name, label, m):
    print(f"[{name}] {label}: dev={m['params']['QS_DEVIATION_ENTRY']} "
          f"bs={m['params']['QS_BS_MIN_PROB']} stop={m['params']['QS_STOP_PCT']} "
          f"conf={m['params']['QS_MIN_CONFIDENCE']}")
    print(f"  Trades: {m['n']}  (W {m['wins']} / L {m['losses']})  WR: {m['wr']:.2f}%")
    print(f"  Gross PnL: ${m['gross_total']:.4f}  Net PnL: ${m['net_pnl']:.4f}  "
          f"PF: {fmt_pf(m['pf'])}")
    print(f"  Max drawdown: {m['max_dd']:.2f}%  Final equity: ${m['final_equity']:.4f}")
    print(f"  Fees: ${m['fee_total']:.4f}  Trades/hour: {m['trades_per_hour']:.2f}  "
          f"Span: {m['span_hours']:.2f}h")
    print(f"  Tiers: {tiers_str(m)}")
    print()


def main():
    t0 = time.time()
    candles = load_candles(DATA_PATH)
    first_ts = int(candles[0].get("time", 0))
    last_ts = int(candles[-1].get("time", len(candles) - 1))
    print(f"Loaded {len(candles)} 1m candles "
          f"({fmt_time(first_ts)} -> {fmt_time(last_ts)}, "
          f"{(last_ts - first_ts) / 3600.0:.2f}h)\n")

    combos = [
        ("1/4", "RECOMMENDED (dev=0.08%, bs=0.55)", {
            "QS_DEVIATION_ENTRY": 0.0008, "QS_BS_MIN_PROB": 0.55,
            "QS_STOP_PCT": 0.0015, "QS_MIN_CONFIDENCE": 60}),
        ("2/4", "LOWER dev/bs/stop", {
            "QS_DEVIATION_ENTRY": 0.0002, "QS_BS_MIN_PROB": 0.50,
            "QS_STOP_PCT": 0.001, "QS_MIN_CONFIDENCE": 60}),
        ("3/4", "HIGHER dev/bs/stop", {
            "QS_DEVIATION_ENTRY": 0.001, "QS_BS_MIN_PROB": 0.70,
            "QS_STOP_PCT": 0.002, "QS_MIN_CONFIDENCE": 60}),
    ]

    results = []
    for idx, (tag, label, params) in enumerate(combos, 1):
        m = run_backtest(candles, params)
        results.append((tag, label, m))
        print_combo(tag, label, m)

    def score(m):
        pf = m["pf"] if m["pf"] != float("inf") else 999.0
        return (pf, m["wr"], m["final_equity"], -m["max_dd"])

    best = max(results, key=lambda r: score(r[2]))
    tag, label, best_m = best

    m4 = run_backtest(candles, best_m["params"])
    print_combo("4/4", "BEST from above + stepwise lots", m4)

    print("=" * 60)
    print("VERDICT (best combo)")
    print("=" * 60)
    print(f"Best combo: {tag} {label} "
          f"(dev={best_m['params']['QS_DEVIATION_ENTRY']}, "
          f"bs={best_m['params']['QS_BS_MIN_PROB']}, "
          f"stop={best_m['params']['QS_STOP_PCT']}, "
          f"conf={best_m['params']['QS_MIN_CONFIDENCE']})")
    print(f"  Trades: {best_m['n']}  WR: {best_m['wr']:.2f}%  "
          f"PF: {fmt_pf(best_m['pf'])}")
    print(f"  Net PnL: ${best_m['net_pnl']:.4f}  Final equity: ${best_m['final_equity']:.4f}")
    print(f"  Max drawdown: {best_m['max_dd']:.2f}%")
    print(f"  Tiers reached: {tiers_str(best_m)}")
    print(f"  $1 -> $5 reached: {'YES' if best_m['target_reached'] else 'NO'}")
    print(f"  75% WR met: {'YES' if best_m['wr'] >= 75.0 else 'NO'}")
    print(f"\nElapsed: {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
