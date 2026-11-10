#!/usr/bin/env python3
"""
Comprehensive backtest + parameter sweep for XRPQuantumScalper (XRPQS).

Loads XRPUSD candle data, runs candle-by-candle through XRPQuantumScalper.evaluate(),
simulates trades (open on valid=True, track stop/target on subsequent candles),
applies maker entry fee (0.02% + 18% GST = 0.0236%) and FREE exit (Scalper Offer),
compounds equity from $1.00 with Kelly position sizing, and tracks drawdown / fees.

Parameter sweep across:
  QS_DEVIATION_ENTRY  [0.001, 0.0015, 0.002, 0.003]
  QS_BS_MIN_PROB      [0.60, 0.65, 0.70, 0.75]
  QS_STOP_PCT         [0.002, 0.003, 0.004, 0.005]
  QS_MIN_CONFIDENCE   [50, 60, 65, 70]
  QS_COOLDOWN_CANDLES [1, 5, 10]

Strategy module-level constants (read at call time inside evaluate()) are
overridden directly on the module object so each combo gets a fresh config
without re-importing.
"""

from __future__ import annotations

import itertools
import json
import math
import os
import sys
import time
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import strategy.xrp_scalp.xrp_quantum_scalp as qs_mod
from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER

MAKER_FEE_WITH_GST = MAKER_FEE_RATE * FEE_GST_MULTIPLIER  # 0.0002 * 1.18 = 0.000236 (0.0236%)
EXIT_FEE = 0.0  # Scalper Offer: free exits
STARTING_BALANCE = 1.0

# --------------------------------------------------------------------------- sweep grid

DEVIATION_ENTRY = [0.001, 0.0015, 0.002, 0.003]
BS_MIN_PROB = [0.60, 0.65, 0.70, 0.75]
STOP_PCT = [0.002, 0.003, 0.004, 0.005]
MIN_CONFIDENCE = [50, 60, 65, 70]
COOLDOWN_CANDLES = [1, 5, 10]

FIXED_PARAMS = {
    "QS_MERTON_MAX_RISK": 100.0,
    "QS_MAX_RISK_PER_TRADE": 0.10,
    "QS_LEVERAGE": 100.0,
    "QS_MAX_HOLD_MINUTES": 60,
    "QS_MIN_DATA_CANDLES": 60,
}

PARAM_NAMES = [
    "QS_DEVIATION_ENTRY",
    "QS_BS_MIN_PROB",
    "QS_STOP_PCT",
    "QS_MIN_CONFIDENCE",
    "QS_COOLDOWN_CANDLES",
]


# --------------------------------------------------------------------------- data loading

def load_candles(path):
    with open(path, "r") as f:
        data = json.load(f)
    if isinstance(data, dict):
        for key in ("candles", "data", "ohlcv", "candles_1m"):
            if key in data and isinstance(data[key], list):
                return data[key]
        if data:
            first = list(data.values())[0]
            if isinstance(first, list):
                return first
    if isinstance(data, list):
        return data
    return list(data)


# --------------------------------------------------------------------------- backtest engine

def apply_params(params):
    """Override strategy module-level constants for this combo."""
    qs_mod.QS_DEVIATION_ENTRY = params["QS_DEVIATION_ENTRY"]
    qs_mod.QS_BS_MIN_PROB = params["QS_BS_MIN_PROB"]
    qs_mod.QS_MIN_CONFIDENCE = int(params["QS_MIN_CONFIDENCE"])
    qs_mod.QS_MERTON_MAX_RISK = params["QS_MERTON_MAX_RISK"]
    qs_mod.QS_STOP_PCT = params["QS_STOP_PCT"]
    qs_mod.QS_COOLDOWN_CANDLES = int(params["QS_COOLDOWN_CANDLES"])
    qs_mod.QS_MAX_RISK_PER_TRADE = params["QS_MAX_RISK_PER_TRADE"]
    qs_mod.QS_LEVERAGE = params["QS_LEVERAGE"]
    qs_mod.QS_MAX_HOLD_MINUTES = int(params["QS_MAX_HOLD_MINUTES"])


def run_backtest(candles, params, collect_trades=False, regime="RANGING"):
    """Single backtest run. Returns (metrics_dict, trades_list)."""
    apply_params(params)
    max_hold = int(params["QS_MAX_HOLD_MINUTES"]) * 60

    strategy = XRPQuantumScalper()
    equity = STARTING_BALANCE
    peak = STARTING_BALANCE
    max_dd = 0.0
    open_trade = None
    trades = []
    fee_total = 0.0
    total_risk = 0.0
    total_notional = 0.0
    total_gross_move = 0.0
    first_time = None
    last_time = None

    for i, candle in enumerate(candles):
        close = float(candle["close"])
        ctime = int(candle.get("time", i))
        if first_time is None:
            first_time = ctime
        last_time = ctime

        analysis = {
            "candles": candles[: i + 1],
            "indicators": {},
            "regime": regime,
            "balance": equity,
            "symbol": "XRPUSD",
        }
        result = strategy.evaluate(analysis)

        # ---- Manage open trade (hard stop / target / time stop) ----
        if open_trade is not None:
            exit_info = None
            side = open_trade["side"]
            stop = open_trade["stop"]
            target = open_trade["target"]
            if ctime - open_trade["opened_at"] > max_hold:
                exit_info = ("time_stop", close)
            elif side == "BUY":
                if close <= stop:
                    exit_info = ("stop", close)
                elif close >= target:
                    exit_info = ("target", close)
            else:
                if close >= stop:
                    exit_info = ("stop", close)
                elif close <= target:
                    exit_info = ("target", close)

            if exit_info is not None:
                reason, exit_price = exit_info
                entry = open_trade["entry"]
                lots = open_trade["lots"]
                side = open_trade["side"]
                gross = (exit_price - entry) * lots if side == "BUY" else (entry - exit_price) * lots
                entry_fee = entry * lots * MAKER_FEE_WITH_GST
                net_pnl = gross - entry_fee
                fee_total += entry_fee
                total_risk += abs(entry - stop) * lots
                total_notional += entry * lots
                total_gross_move += abs(exit_price - entry) * lots
                equity += net_pnl
                peak = max(peak, equity)
                dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
                max_dd = max(max_dd, dd)
                trades.append(
                    {
                        "side": side,
                        "entry": entry,
                        "exit": exit_price,
                        "stop": stop,
                        "target": target,
                        "result": "WIN" if net_pnl > 0 else "LOSS",
                        "reason": reason,
                        "pnl": net_pnl,
                        "gross": gross,
                        "fee": entry_fee,
                        "lots": lots,
                        "confidence": open_trade["confidence"],
                        "bs_prob": open_trade["bs_prob"],
                        "jump_risk": open_trade["jump_risk"],
                        "bars_held": i - open_trade["opened_at_index"],
                        "time": ctime,
                    }
                )
                open_trade = None
                continue  # one trade per candle max; don't re-enter on exit candle

        # ---- New entry ----
        if open_trade is None and result and result.get("valid"):
            side = result["side"]
            entry = close
            stop = result["structural_sl"]
            target = result["structural_tp"]
            lots = float(result["lots"])
            conf = int(result["confidence"])

            liq_ok, _ = liquidation_guard(
                entry,
                stop,
                leverage=float(params["QS_LEVERAGE"]),
                balance=equity,
                lots=lots,
            )
            if not liq_ok:
                continue

            opened_at = ctime
            open_trade = {
                "side": side,
                "entry": entry,
                "stop": stop,
                "target": target,
                "lots": lots,
                "confidence": conf,
                "opened_at": opened_at,
                "opened_at_index": i,
                "bs_prob": float(result.get("bs_probability", 0.0) or 0.0),
                "jump_risk": float(result.get("merton_jump_risk", 0.0) or 0.0),
            }
            # Reset strategy's internal open-trade tracker so it does not
            # double-track positions we manage externally.
            strategy._open_trade = None

    # ---- Close any open trade at end of data ----
    if open_trade is not None:
        close = float(candles[-1]["close"])
        entry = open_trade["entry"]
        lots = open_trade["lots"]
        stop = open_trade["stop"]
        side = open_trade["side"]
        gross = (close - entry) * lots if side == "BUY" else (entry - close) * lots
        entry_fee = entry * lots * MAKER_FEE_WITH_GST
        net_pnl = gross - entry_fee
        fee_total += entry_fee
        total_risk += abs(entry - stop) * lots
        total_notional += entry * lots
        total_gross_move += abs(close - entry) * lots
        equity += net_pnl
        peak = max(peak, equity)
        dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
        trades.append(
            {
                "side": side,
                "entry": entry,
                "exit": close,
                "stop": stop,
                "target": open_trade["target"],
                "result": "WIN" if net_pnl > 0 else "LOSS",
                "reason": "end_of_data",
                "pnl": net_pnl,
                "gross": gross,
                "fee": entry_fee,
                "lots": lots,
                "confidence": open_trade["confidence"],
                "bs_prob": open_trade["bs_prob"],
                "jump_risk": open_trade["jump_risk"],
                "bars_held": len(candles) - 1 - open_trade["opened_at_index"],
                "time": int(candles[-1].get("time", len(candles) - 1)),
            }
        )

    # ---- Metrics ----
    n = len(trades)
    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = (len(wins) / n * 100.0) if n else 0.0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0)
    net_pnl = equity - STARTING_BALANCE
    total_return_pct = (equity / STARTING_BALANCE - 1.0) * 100.0
    fee_pct_notional = (fee_total / total_notional * 100.0) if total_notional > 0 else 0.0
    fee_share_of_risk = (fee_total / total_risk * 100.0) if total_risk > 0 else 0.0
    fee_share_of_move = (fee_total / total_gross_move * 100.0) if total_gross_move > 0 else 0.0

    # trades per day
    span_days = 0.0
    if first_time is not None and last_time is not None and last_time > first_time:
        span_days = (last_time - first_time) / 86400.0
    trades_per_day = (n / span_days) if span_days > 0 else 0.0

    avg_bars_held = (sum(t["bars_held"] for t in trades) / n) if n else 0.0

    metrics = {
        "n": n,
        "wins": len(wins),
        "losses": len(losses),
        "wr": wr,
        "pf": pf,
        "gross_win": gross_win,
        "gross_loss": gross_loss,
        "net_pnl": net_pnl,
        "final_equity": equity,
        "total_return_pct": total_return_pct,
        "max_dd": max_dd,
        "fee_total": fee_total,
        "fee_pct_notional": fee_pct_notional,
        "fee_share_of_risk": fee_share_of_risk,
        "fee_share_of_move": fee_share_of_move,
        "trades_per_day": trades_per_day,
        "avg_bars_held": avg_bars_held,
        "span_days": span_days,
        "targets_met": 0,
    }

    # ---- Target checks ----
    targets = {
        "WR >= 75%": wr >= 75.0,
        "PF >= 1.50": pf >= 1.50,
        "Fee share of move <= 20%": fee_share_of_move <= 20.0,
        "Max DD <= 10%": max_dd <= 10.0,
        "Equity $1 -> $5": equity >= 5.0,
    }
    metrics["targets"] = targets
    metrics["targets_met"] = sum(1 for v in targets.values() if v)

    return metrics, trades


# --------------------------------------------------------------------------- reporting

def fmt_pf(v):
    return "inf" if v == float("inf") else f"{v:.2f}"


def print_trade_table(trades, title="Trades", max_rows=None):
    print(f"\n{title} (n={len(trades)})")
    print(
        f"{'#':>3} {'Side':<4} {'Entry':>9} {'Stop':>9} {'Target':>9} "
        f"{'Exit':>9} {'PnL':>9} {'Fee':>7} {'R':>4} {'Conf':>4} {'BS%':>6} {'Jump':>5} {'Bars':>4} Reason"
    )
    rows = trades if max_rows is None else trades[:max_rows]
    for idx, t in enumerate(rows, 1):
        r = (abs(t["exit"] - t["entry"]) / abs(t["entry"] - t["stop"])) if abs(t["entry"] - t["stop"]) > 0 else 0.0
        print(
            f"{idx:>3} {t['side']:<4} {t['entry']:>9.4f} {t['stop']:>9.4f} "
            f"{t['target']:>9.4f} {t['exit']:>9.4f} {t['pnl']:>9.4f} {t['fee']:>7.4f} "
            f"{r:>4.2f} {t['confidence']:>4} {t['bs_prob']*100:>6.1f} {t['jump_risk']:>5.0f} "
            f"{t['bars_held']:>4} {t['reason']}"
        )
    if max_rows is not None and len(trades) > max_rows:
        remaining = len(trades) - max_rows
        print(f"  ... ({remaining} more trades)")


def print_metrics(metrics, params=None, label=""):
    head = f"--- {label} ---" if label else "--- Metrics ---"
    print(head)
    if params:
        print(
            f"Params: dev={params['QS_DEVIATION_ENTRY']} bs={params['QS_BS_MIN_PROB']} "
            f"stop={params['QS_STOP_PCT']} conf={params['QS_MIN_CONFIDENCE']} "
            f"cool={params['QS_COOLDOWN_CANDLES']}"
        )
    print(f"  Trades: {metrics['n']}  (W {metrics['wins']} / L {metrics['losses']})")
    print(f"  Win rate: {metrics['wr']:.2f}%")
    print(f"  Profit factor: {fmt_pf(metrics['pf'])}")
    print(f"  Net PnL: ${metrics['net_pnl']:.4f}")
    print(f"  Final equity: ${metrics['final_equity']:.4f}  ({metrics['total_return_pct']:.2f}%)")
    print(f"  Max drawdown: {metrics['max_dd']:.2f}%")
    print(f"  Fees total: ${metrics['fee_total']:.4f}")
    print(f"  Fee % of notional: {metrics['fee_pct_notional']:.2f}%")
    print(f"  Fee share of risk: {metrics['fee_share_of_risk']:.2f}%")
    print(f"  Fee share of move: {metrics['fee_share_of_move']:.2f}%")
    print(f"  Trades/day: {metrics['trades_per_day']:.2f}")
    print(f"  Avg bars held: {metrics['avg_bars_held']:.1f}")
    print(f"  Span: {metrics['span_days']:.2f} days")
    print(f"  Targets met: {metrics['targets_met']}/5")
    for k, v in metrics["targets"].items():
        print(f"    [{'OK' if v else '  '}] {k}")
    print()


def sweep_score(metrics):
    """Composite score: prioritize targets met, then PF, then WR, then equity."""
    return (
        metrics["targets_met"],
        metrics["pf"] if metrics["pf"] != float("inf") else 999.0,
        metrics["wr"],
        metrics["final_equity"],
        -metrics["max_dd"],
    )


def main():
    t0 = time.time()

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candles_1m = load_candles(os.path.join(base_dir, "data", "candles", "XRPUSD", "1m.json"))
    candles_15m = load_candles(os.path.join(base_dir, "data", "candles", "XRPUSD", "15m.json"))
    try:
        candles_5m = load_candles(os.path.join(base_dir, "data", "candles", "XRPUSD", "5m.json"))
    except Exception as e:
        print(f"WARNING: could not load 5m data: {e}")
        candles_5m = None

    print(f"Loaded 1m: {len(candles_1m)} candles | 15m: {len(candles_15m)} candles | "
          f"5m: {len(candles_5m) if candles_5m else 0} candles\n")

    # =======================================================================
    # 1) Baseline backtest with default params - report every trade
    # =======================================================================
    default_params = dict(FIXED_PARAMS)
    default_params.update(
        {
            "QS_DEVIATION_ENTRY": 0.002,
            "QS_BS_MIN_PROB": 0.70,
            "QS_STOP_PCT": 0.003,
            "QS_MIN_CONFIDENCE": 65,
            "QS_COOLDOWN_CANDLES": 5,
        }
    )
    print("=" * 70)
    print("BASELINE BACKTEST (default params) - 1m")
    print("=" * 70)
    base_metrics, base_trades = run_backtest(candles_1m, default_params, collect_trades=True)
    print_metrics(base_metrics, default_params, label="Baseline 1m")
    print_trade_table(base_trades, title="Baseline 1m - all trades")

    # Save all trades for inspection
    out_path = os.path.join(base_dir, "tools", "backtest_xrpqs_trades.json")
    with open(out_path, "w") as f:
        json.dump({"params": default_params, "metrics": base_metrics, "trades": base_trades}, f, indent=1)
    print(f"Saved full trade log to {out_path}")

    # =======================================================================
    # 2) Full parameter sweep on 1m
    # =======================================================================
    print("=" * 70)
    print("PARAMETER SWEEP - 1m")
    print("=" * 70)
    param_values = [
        DEVIATION_ENTRY,
        BS_MIN_PROB,
        STOP_PCT,
        MIN_CONFIDENCE,
        COOLDOWN_CANDLES,
    ]
    combos = list(itertools.product(*param_values))
    print(f"Total combos: {len(combos)}  |  candles: {len(candles_1m)}\n")

    sweep_results = []
    for combo_idx, combo in enumerate(combos, 1):
        params = dict(FIXED_PARAMS)
        for name, val in zip(PARAM_NAMES, combo):
            params[name] = val
        metrics, _ = run_backtest(candles_1m, params)
        row = dict(params)
        row.update(metrics)
        sweep_results.append(row)
        if combo_idx % 50 == 0 or combo_idx == len(combos):
            elapsed = time.time() - t0
            print(f"  [{combo_idx:>4}/{len(combos)}] dev={combo[0]} bs={combo[1]} "
                  f"stop={combo[2]} conf={combo[3]} cool={combo[4]} -> "
                  f"trades={metrics['n']} WR={metrics['wr']:.1f}% PF={fmt_pf(metrics['pf'])} "
                  f"DD={metrics['max_dd']:.1f}% eq=${metrics['final_equity']:.2f} "
                  f"targets={metrics['targets_met']}/5  ({elapsed:.1f}s)")

    sweep_results.sort(key=sweep_score, reverse=True)

    print("\n" + "=" * 70)
    print("SWEEP RESULTS TABLE (1m) - sorted by composite score")
    print("=" * 70)
    print(
        f"{'rank':>4} {'dev':>6} {'bs':>6} {'stop':>6} {'conf':>6} {'cool':>6} "
        f"{'trades':>6} {'WR%':>7} {'PF':>7} {'netPnL':>9} {'DD%':>7} {'fee%':>7} "
        f"{'equity':>8} {'tgt':>5}"
    )
    for rank, r in enumerate(sweep_results, 1):
        print(
            f"{rank:>4} {r['QS_DEVIATION_ENTRY']:>6} {r['QS_BS_MIN_PROB']:>6} "
            f"{r['QS_STOP_PCT']:>6} {r['QS_MIN_CONFIDENCE']:>6} {r['QS_COOLDOWN_CANDLES']:>6} "
            f"{r['n']:>6} {r['wr']:>6.1f} {fmt_pf(r['pf']):>7} {r['net_pnl']:>9.4f} "
            f"{r['max_dd']:>6.1f} {r['fee_share_of_move']:>6.1f} {r['final_equity']:>8.4f} "
            f"{r['targets_met']:>5}"
        )

    # Save sweep to JSON
    sweep_path = os.path.join(base_dir, "tools", "backtest_xrpqs_sweep.json")
    with open(sweep_path, "w") as f:
        json.dump(sweep_results, f, indent=1)
    print(f"\nSaved sweep results to {sweep_path}")

    best = sweep_results[0]
    print("\n" + "=" * 70)
    print("BEST PARAMETER COMBINATION (1m)")
    print("=" * 70)
    print_metrics(best, best, label="Best 1m")

    # =======================================================================
    # 3) Detailed trade report for the best combo
    # =======================================================================
    print("=" * 70)
    print("BEST COMBO - ALL TRADES (1m)")
    print("=" * 70)
    _, best_trades = run_backtest(candles_1m, best, collect_trades=True)
    print_trade_table(best_trades, title="Best 1m - all trades")

    # =======================================================================
    # 4) 15m timeframe sweep (small data)
    # =======================================================================
    print("=" * 70)
    print("PARAMETER SWEEP - 15m")
    print("=" * 70)
    sweep_15m = []
    for combo in combos:
        params = dict(FIXED_PARAMS)
        for name, val in zip(PARAM_NAMES, combo):
            params[name] = val
        metrics, _ = run_backtest(candles_15m, params)
        row = dict(params)
        row.update(metrics)
        sweep_15m.append(row)
    sweep_15m.sort(key=sweep_score, reverse=True)
    print(
        f"{'rank':>4} {'dev':>6} {'bs':>6} {'stop':>6} {'conf':>6} {'cool':>6} "
        f"{'trades':>6} {'WR%':>7} {'PF':>7} {'netPnL':>9} {'DD%':>7} {'fee%':>7} "
        f"{'equity':>8} {'tgt':>5}"
    )
    for rank, r in enumerate(sweep_15m[:15], 1):
        print(
            f"{rank:>4} {r['QS_DEVIATION_ENTRY']:>6} {r['QS_BS_MIN_PROB']:>6} "
            f"{r['QS_STOP_PCT']:>6} {r['QS_MIN_CONFIDENCE']:>6} {r['QS_COOLDOWN_CANDLES']:>6} "
            f"{r['n']:>6} {r['wr']:>6.1f} {fmt_pf(r['pf']):>7} {r['net_pnl']:>9.4f} "
            f"{r['max_dd']:>6.1f} {r['fee_share_of_move']:>6.1f} {r['final_equity']:>8.4f} "
            f"{r['targets_met']:>5}"
        )
    best_15m = sweep_15m[0]
    print(f"\nBest 15m combo: dev={best_15m['QS_DEVIATION_ENTRY']} bs={best_15m['QS_BS_MIN_PROB']} "
          f"stop={best_15m['QS_STOP_PCT']} conf={best_15m['QS_MIN_CONFIDENCE']} "
          f"cool={best_15m['QS_COOLDOWN_CANDLES']} | trades={best_15m['n']} "
          f"WR={best_15m['wr']:.1f}% PF={fmt_pf(best_15m['pf'])} "
          f"DD={best_15m['max_dd']:.1f}% eq=${best_15m['final_equity']:.4f} "
          f"targets={best_15m['targets_met']}/5")

    # =======================================================================
    # 5) 5m timeframe - default + best combo only (large data)
    # =======================================================================
    if candles_5m:
        print("=" * 70)
        print("5M TIMEFRAME TESTS")
        print("=" * 70)
        for label, params in [("Default", default_params), ("Best-from-1m", best)]:
            metrics, _ = run_backtest(candles_5m, params)
            print(f"\n5m - {label}: dev={params['QS_DEVIATION_ENTRY']} bs={params['QS_BS_MIN_PROB']} "
                  f"stop={params['QS_STOP_PCT']} conf={params['QS_MIN_CONFIDENCE']} "
                  f"cool={params['QS_COOLDOWN_CANDLES']}")
            print_metrics(metrics, params, label=f"5m {label}")

    # =======================================================================
    # 6) Verdict
    # =======================================================================
    print("=" * 70)
    print("VERDICT - TARGETS vs BEST (1m)")
    print("=" * 70)
    targets = best["targets"]
    all_met = all(targets.values())
    print(
        f"Best combo: dev={best['QS_DEVIATION_ENTRY']} bs={best['QS_BS_MIN_PROB']} "
        f"stop={best['QS_STOP_PCT']} conf={best['QS_MIN_CONFIDENCE']} cool={best['QS_COOLDOWN_CANDLES']}"
    )
    print(f"  Trades: {best['n']}  WR: {best['wr']:.2f}%  PF: {fmt_pf(best['pf'])}")
    print(f"  Net PnL: ${best['net_pnl']:.4f}  Final equity: ${best['final_equity']:.4f}")
    print(f"  Max DD: {best['max_dd']:.2f}%  Fee share of move: {best['fee_share_of_move']:.2f}%")
    print(f"  Targets met: {best['targets_met']}/5")
    for k, v in targets.items():
        print(f"    [{'OK' if v else '  '}] {k}")
    print(f"\nALL TARGETS MET: {'YES' if all_met else 'NO'}")
    print(f"\nElapsed: {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
