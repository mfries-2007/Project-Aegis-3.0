#!/usr/bin/env python3
"""
Backtest harness for XRPQuantumScalper against XRPUSD 1m candle data.

Runs candle-by-candle through evaluate(), simulates trades with stop/target
tracking on subsequent candle high/low, applies fees, compounds equity,
and reports all viability targets. Includes a 27-combo parameter sweep.

Usage:
    python tools/test_xrp_quantum_scalp.py                    # default params
    python tools/test_xrp_quantum_scalp.py --sweep             # parameter sweep
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from config.instruments import TAKER_FEE_WITH_GST, MAKER_FEE_WITH_GST

CANDLE_PATH = "data/candles/XRPUSD/1m.json"
STARTING_BALANCE = 1.0
MIN_DATA_CANDLES = 100


def load_candles(path):
    with open(path, "r") as f:
        return json.load(f)


def build_analysis(candles_so_far, balance, regime="RANGING"):
    return {
        "candles": candles_so_far,
        "indicators": {},
        "regime": regime,
        "balance": balance,
        "symbol": "XRPUSD",
    }


def _make_strategy(deviation_entry, bs_min_prob, merton_max_risk):
    """Set env vars and (re)import the strategy so env-configured knobs apply."""
    os.environ["AEGIS_QS_DEVIATION_ENTRY"] = str(deviation_entry)
    os.environ["AEGIS_QS_BS_MIN_PROB"] = str(bs_min_prob)
    os.environ["AEGIS_QS_MERTON_MAX_RISK"] = str(merton_max_risk)
    import strategy.xrp_scalp.xrp_quantum_scalp as qs_module
    importlib.reload(qs_module)
    return qs_module.XRPQuantumScalper, qs_module


def run_backtest(candles, deviation_entry=1.5, bs_min_prob=0.65,
                 merton_max_risk=40.0, starting_balance=STARTING_BALANCE):
    StrategyCls, qs_mod = _make_strategy(deviation_entry, bs_min_prob, merton_max_risk)

    fee_taker = TAKER_FEE_WITH_GST
    fee_maker = MAKER_FEE_WITH_GST
    max_hold_minutes = getattr(qs_mod, "QS_MAX_HOLD_MINUTES", 60)

    strategy = StrategyCls()
    balance = starting_balance
    trades = []
    open_trade = None
    cum_fees = 0.0
    equity_points = [(candles[0]["time"], starting_balance)]

    for i in range(len(candles)):
        candles_so_far = candles[:i + 1]
        analysis = build_analysis(candles_so_far, balance)
        result = strategy.evaluate(analysis)
        candle = candles[i]
        high = float(candle["high"])
        low = float(candle["low"])
        close = float(candle["close"])
        ctime = int(candle.get("time", i))

        # ---- Manage open trade (exit on high/low of subsequent candles) ----
        if open_trade is not None:
            exit_price = None
            exit_reason = None

            if open_trade["side"] == "BUY":
                if low <= open_trade["stop"]:
                    exit_price = open_trade["stop"]
                    exit_reason = "stop"
                elif high >= open_trade["target"]:
                    exit_price = open_trade["target"]
                    exit_reason = "target"
            else:
                if high >= open_trade["stop"]:
                    exit_price = open_trade["stop"]
                    exit_reason = "stop"
                elif low <= open_trade["target"]:
                    exit_price = open_trade["target"]
                    exit_reason = "target"

            if exit_price is None and ctime - open_trade["opened_at"] > max_hold_minutes * 60:
                exit_price = close
                exit_reason = "time_stop"

            if exit_price is not None:
                lots = open_trade["lots"]
                entry = open_trade["entry"]
                side = open_trade["side"]

                gross = (exit_price - entry) * lots if side == "BUY" else (entry - exit_price) * lots

                entry_rate = fee_maker if open_trade.get("maker_entry", True) else fee_taker
                entry_fee = entry * lots * entry_rate
                exit_fee = exit_price * lots * fee_taker
                total_fees = entry_fee + exit_fee
                net = gross - total_fees
                cum_fees += total_fees

                balance += net
                risk_dist = abs(entry - open_trade["stop"]) * lots
                R = net / risk_dist if risk_dist > 0 else 0.0

                trades.append({
                    "entry": entry, "side": side,
                    "stop": open_trade["stop"], "target": open_trade["target"],
                    "exit": exit_price, "exit_reason": exit_reason,
                    "pnl": net, "R": R, "confidence": open_trade["confidence"],
                    "merton_jump_risk": open_trade.get("merton_jump_risk", 0.0),
                    "bs_probability": open_trade.get("bs_probability", 0.0),
                    "lots": lots, "fees": total_fees,
                })

                open_trade = None
                strategy._open_trade = None
                equity_points.append((ctime, balance))
                continue

        # ---- Look for new entry (only when flat) ----
        if open_trade is None and result.get("valid") and result.get("side") in ("BUY", "SELL"):
            entry_price = close
            open_trade = {
                "side": result["side"],
                "entry": entry_price,
                "stop": result["structural_sl"],
                "target": result["structural_tp"],
                "opened_at": ctime,
                "lots": result.get("lots", 1.0),
                "confidence": result.get("confidence", 0),
                "merton_jump_risk": result.get("merton_jump_risk", 0.0),
                "bs_probability": result.get("bs_probability", 0.0),
                "maker_entry": result.get("rest_level") is not None,
            }
            strategy._open_trade = None
            equity_points.append((ctime, balance))

    # Flatten any remaining open trade at the last close
    if open_trade is not None:
        exit_price = float(candles[-1]["close"])
        lots = open_trade["lots"]
        entry = open_trade["entry"]
        side = open_trade["side"]
        gross = (exit_price - entry) * lots if side == "BUY" else (entry - exit_price) * lots
        entry_rate = fee_maker if open_trade.get("maker_entry", True) else fee_taker
        entry_fee = entry * lots * entry_rate
        exit_fee = exit_price * lots * fee_taker
        total_fees = entry_fee + exit_fee
        net = gross - total_fees
        balance += net
        cum_fees += total_fees
        risk_dist = abs(entry - open_trade["stop"]) * lots
        R = net / risk_dist if risk_dist > 0 else 0.0
        trades.append({
            "entry": entry, "side": side,
            "stop": open_trade["stop"], "target": open_trade["target"],
            "exit": exit_price, "exit_reason": "end_of_data",
            "pnl": net, "R": R, "confidence": open_trade["confidence"],
            "merton_jump_risk": open_trade.get("merton_jump_risk", 0.0),
            "bs_probability": open_trade.get("bs_probability", 0.0),
            "lots": lots, "fees": total_fees,
        })

    return _compute_metrics(trades, balance, starting_balance, cum_fees, candles, equity_points)


def _compute_metrics(trades, final_balance, starting_balance, cum_fees, candles, equity_points):
    n = len(trades)
    if n == 0:
        return {
            "n_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
            "gross_pnl": 0.0, "net_pnl": 0.0, "profit_factor": None,
            "max_drawdown": 0.0, "max_drawdown_pct": 0.0,
            "fee_total": 0.0, "fee_share": 0.0, "fee_share_pct": 0.0,
            "final_equity": final_balance, "total_return_pct": 0.0,
            "trades_per_day": 0.0, "avg_R": 0.0,
            "trades": [], "equity_points": equity_points,
        }

    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] < 0]
    win_rate = 100.0 * len(wins) / n

    gross_pnl = sum(t["pnl"] for t in trades)
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = -sum(t["pnl"] for t in losses)
    profit_factor = gross_win / gross_loss if gross_loss > 0 else None

    eq_values = [e[1] for e in equity_points]
    running_max = np.maximum.accumulate(eq_values)
    drawdowns = eq_values - running_max
    max_dd = float(np.min(drawdowns)) if len(drawdowns) > 0 else 0.0
    max_dd_pct = abs(max_dd) / starting_balance * 100.0 if starting_balance > 0 else 0.0

    total_move = sum(abs(t["exit"] - t["entry"]) * t.get("lots", 1.0) for t in trades)
    fee_share = cum_fees / total_move if total_move > 0 else 0.0

    if len(candles) > 1:
        span_minutes = (candles[-1]["time"] - candles[0]["time"]) / 60.0
        days = span_minutes / (24.0 * 60.0)
        trades_per_day = n / days if days > 0 else 0.0
    else:
        trades_per_day = 0.0

    avg_R = sum(t["R"] for t in trades) / n

    return {
        "n_trades": n, "wins": len(wins), "losses": len(losses),
        "win_rate": win_rate, "gross_pnl": gross_pnl, "net_pnl": gross_pnl,
        "profit_factor": profit_factor,
        "max_drawdown": max_dd, "max_drawdown_pct": max_dd_pct,
        "fee_total": cum_fees, "fee_share": fee_share, "fee_share_pct": fee_share * 100.0,
        "final_equity": final_balance,
        "total_return_pct": (final_balance / starting_balance - 1.0) * 100.0,
        "trades_per_day": trades_per_day, "avg_R": avg_R,
        "trades": trades, "equity_points": equity_points,
    }


def print_metrics(m, label=""):
    print(f"\n{'='*60}")
    if label:
        print(f"=== {label} ===")
    print(f"{'='*60}")
    print(f"Total trades : {m['n_trades']}")
    print(f"Wins         : {m['wins']}")
    print(f"Losses       : {m['losses']}")
    wr_flag = "PASS" if m["win_rate"] >= 75 else "FAIL"
    print(f"Win rate     : {m['win_rate']:.2f}%  (target >= 75%) [{wr_flag}]")
    print(f"Gross PnL    : ${m['gross_pnl']:.4f}")
    print(f"Net PnL      : ${m['net_pnl']:.4f}")
    pf = m["profit_factor"]
    pf_str = f"{pf:.3f}" if pf is not None else "N/A (no losses)"
    pf_flag = "PASS" if pf is not None and pf >= 1.50 else "FAIL"
    print(f"Profit factor: {pf_str}  (target >= 1.50) [{pf_flag}]")
    print(f"Max drawdown : ${m['max_drawdown']:.4f} ({m['max_drawdown_pct']:.2f}%)  (target <= 10%)")
    dd_flag = "PASS" if m["max_drawdown_pct"] <= 10 else "FAIL"
    print(f"                        [{dd_flag}]")
    print(f"Fee total    : ${m['fee_total']:.4f}")
    print(f"Fee share    : {m['fee_share_pct']:.2f}%  (target <= 20%)")
    fs_flag = "PASS" if m["fee_share_pct"] <= 20 else "FAIL"
    print(f"                        [{fs_flag}]")
    print(f"Final equity : ${m['final_equity']:.4f}  (target $1 -> $5)")
    print(f"Total return : {m['total_return_pct']:.2f}%")
    print(f"Trades/day   : {m['trades_per_day']:.2f}")
    print(f"Avg R        : {m['avg_R']:.3f}")
    print(f"{'='*60}")


def print_trades(m):
    if m["n_trades"] == 0:
        print("\n--- No trades ---")
        return
    print(f"\n--- Trade Detail ({m['n_trades']} trades) ---")
    print(f"{'#':>3} {'Side':>5} {'Entry':>10} {'Stop':>10} {'Target':>10} {'Exit':>10} {'Reason':>12} {'PnL':>10} {'R':>7} {'Conf':>5} {'JumpRisk':>9} {'BSProb':>8}")
    for i, t in enumerate(m["trades"], 1):
        print(f"{i:>3} {t['side']:>5} {t['entry']:>10.4f} {t['stop']:>10.4f} {t['target']:>10.4f} {t['exit']:>10.4f} {t['exit_reason']:>12} {t['pnl']:>10.4f} {t['R']:>7.3f} {t['confidence']:>5} {t['merton_jump_risk']:>9.1f} {t['bs_probability']:>8.3f}")


def main():
    parser = argparse.ArgumentParser(description="Backtest XRPQuantumScalper")
    parser.add_argument("--deviation-entry", type=float, default=1.5)
    parser.add_argument("--bs-min-prob", type=float, default=0.65)
    parser.add_argument("--merton-max-risk", type=float, default=40.0)
    parser.add_argument("--sweep", action="store_true", help="Run 27-combo parameter sweep")
    parser.add_argument("--no-trades", action="store_true", help="Skip printing individual trades")
    args = parser.parse_args()

    candles = load_candles(CANDLE_PATH)
    print(f"Loaded {len(candles)} candles from {CANDLE_PATH}")
    print(f"Time range: {candles[0]['time']} to {candles[-1]['time']}")
    print(f"Starting balance: ${STARTING_BALANCE}")
    print(f"Fee rates: taker={TAKER_FEE_WITH_GST:.6f} ({TAKER_FEE_WITH_GST*100:.3f}%), maker={MAKER_FEE_WITH_GST:.6f} ({MAKER_FEE_WITH_GST*100:.3f}%)")

    if args.sweep:
        run_sweep(candles)
    else:
        m = run_backtest(candles, args.deviation_entry, args.bs_min_prob, args.merton_max_risk)
        print_metrics(m, f"DEV={args.deviation_entry} BS={args.bs_min_prob} MERTON={args.merton_max_risk}")
        if not args.no_trades:
            print_trades(m)


def run_sweep(candles):
    deviations = [1.0, 1.5, 2.0]
    bs_probs = [0.60, 0.65, 0.70]
    merton_risks = [30, 40, 50]

    results = []
    for dev in deviations:
        for bs in bs_probs:
            for mr in merton_risks:
                m = run_backtest(candles, dev, bs, float(mr))
                results.append({
                    "deviation_entry": dev,
                    "bs_min_prob": bs,
                    "merton_max_risk": mr,
                    "metrics": {k: v for k, v in m.items() if k not in ("trades", "equity_points")},
                })
                pf = m["profit_factor"]
                pf_str = f"{pf:.3f}" if pf is not None else "N/A"
                print(f"DEV={dev} BS={bs} MERTON={mr}: trades={m['n_trades']} WR={m['win_rate']:.2f}% PF={pf_str} net=${m['net_pnl']:.4f} DD={m['max_drawdown_pct']:.2f}% fee={m['fee_share_pct']:.2f}%")

    valid = [r for r in results if r["metrics"]["n_trades"] > 0]
    print(f"\n{'='*60}")
    if valid:
        best = min(valid, key=lambda r: abs(r["metrics"]["win_rate"] - 75.0))
        print("BEST PARAMS (closest to 75% WR while >0 trades):")
        print(f"  QS_DEVIATION_ENTRY = {best['deviation_entry']}")
        print(f"  QS_BS_MIN_PROB     = {best['bs_min_prob']}")
        print(f"  QS_MERTON_MAX_RISK = {best['merton_max_risk']}")
        print_metrics(best["metrics"], "BEST COMBINATION")
    else:
        print("No parameter combination produced any trades.")

    print(f"\n{'='*60}")
    print("FULL SWEEP RESULTS:")
    print(f"{'DEV':>6} {'BS':>6} {'MERTON':>8} {'Trades':>7} {'WR%':>7} {'PF':>8} {'Net$':>10} {'DD%':>7} {'Fee%':>7}")
    for r in results:
        m = r["metrics"]
        pf = f"{m['profit_factor']:.3f}" if m["profit_factor"] is not None else "   N/A"
        print(f"{r['deviation_entry']:>6.1f} {r['bs_min_prob']:>6.2f} {r['merton_max_risk']:>8.0f} {m['n_trades']:>7} {m['win_rate']:>7.2f} {pf:>8} {m['net_pnl']:>10.4f} {m['max_drawdown_pct']:>7.2f} {m['fee_share_pct']:>7.2f}")


if __name__ == "__main__":
    main()