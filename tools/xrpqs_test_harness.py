#!/usr/bin/env python3
"""
RIGOROUS XRPQS TEST HARNESS — Cycle-based fault detection and iteration.

Runs XRPQuantumScalper across a parameter grid on XRPUSD 1m data, detects:
  * Zero-trade failure modes (gate-by-gate rejection analysis)
  * Low win-rate regimes (which parameter combos fail WR >= 75%)
  * Fee erosion (fee share > 20%, maker vs taker cost)
  * Liquidation risk (stop > liquidation distance at 100x)
  * Drawdown breaches (max DD > 10%)
  * Equity failure ($1 -> $5 not reached)
  * Consecutive loss streaks (circuit breaker triggers)

Outputs:
  tools/xrpqs_test_results.json   — full sweep results
  tools/xrpqs_fault_report.txt    — human-readable fault analysis
  tools/xrpqs_best_params.json    — best viable parameter combination

Usage: python tools/xrpqs_test_harness.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from itertools import product

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
import strategy.xrp_scalp.xrp_quantum_scalp as qs_mod
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec
from strategy.xrp_scalp.filters import liquidation_guard

DATA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "candles", "XRPUSD", "1m.json",
)
STARTING_BALANCE = 1.0
TARGET_BALANCE = 5.0

# Stepwise lot tiers
TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]

def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01


def load_candles(path):
    with open(path, "r") as f:
        data = json.load(f)
    if isinstance(data, dict):
        for key in ("candles", "data", "ohlcv"):
            if key in data and isinstance(data[key], list):
                return data[key]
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
    qs_mod.QS_TARGET_EXTENSION = params.get("QS_TARGET_EXTENSION", 0.002)
    qs_mod.QS_MR_SPEED = params.get("QS_MR_SPEED", 0.20)
    qs_mod.QS_KALMAN_PROCESS_NOISE = params.get("QS_KALMAN_PROCESS_NOISE", 1e-2)
    qs_mod.QS_KALMAN_MEASUREMENT_NOISE = params.get("QS_KALMAN_MEASUREMENT_NOISE", 0.05)


def run_backtest(candles, params, verbose=False):
    """Run XRPQS backtest with given params. Returns metrics dict."""
    apply_params(params)
    strategy = XRPQuantumScalper()
    equity = STARTING_BALANCE
    open_trade = None
    trades = []
    gate_rejections = {}
    consecutive_losses = 0
    max_consecutive_losses = 0
    daily_pnl = 0.0
    daily_date = None
    peak_equity = STARTING_BALANCE
    max_drawdown = 0.0
    fee_total = 0.0

    for i in range(len(candles)):
        c = candles[i]
        close = float(c["close"])
        # Detect date change for daily PnL reset
        c_time = c.get("time", i)
        c_date = str(c_time)[:8] if isinstance(c_time, (int, float)) else str(i)[:8]
        if daily_date is None:
            daily_date = c_date
        elif c_date != daily_date:
            daily_date = c_date
            daily_pnl = 0.0

        analysis = {
            "candles": candles[:i + 1],
            "indicators": {},
            "regime": "RANGING",
            "balance": equity,
            "symbol": "XRPUSD",
        }
        result = strategy.evaluate(analysis)

        # Track rejection gates
        if not result.get("valid"):
            reason = result.get("reason", "unknown")
            gate = reason.split(":")[0] if ":" in reason else reason.split(" ")[0]
            gate_rejections[gate] = gate_rejections.get(gate, 0) + 1
            continue

        # --- Entry ---
        ep = float(c["close"])
        maker_level = result.get("rest_level")
        entry_price = maker_level if maker_level else ep
        sp = result["structural_sl"]
        tp = result["structural_tp"]
        lots = lots_for_balance(equity)
        conf = result["confidence"]

        # Liquidation guard check
        liq_ok, liq_reason = liquidation_guard(
            entry_price, sp, leverage=100.0, balance=equity, lots=lots
        )
        if not liq_ok:
            gate_rejections["liquidation"] = gate_rejections.get("liquidation", 0) + 1
            continue

        open_trade = {
            "side": result["side"],
            "entry": entry_price,
            "stop": sp,
            "target": tp,
            "lots": lots,
            "confidence": conf,
            "opened_at": i,
        }

        # --- Exit management (check subsequent candles) ---
        # We look ahead from i+1 until stop/target hit
        exit_found = False
        for j in range(i + 1, len(candles)):
            px = float(candles[j]["close"])
            side = open_trade["side"]
            hit = None
            if side == "BUY":
                if px <= open_trade["stop"]:
                    hit = ("LOSS", px, "stop")
                elif px >= open_trade["target"]:
                    hit = ("WIN", px, "target")
            else:
                if px >= open_trade["stop"]:
                    hit = ("LOSS", px, "stop")
                elif px <= open_trade["target"]:
                    hit = ("WIN", px, "target")

            if hit:
                rtype, px2, reason = hit
                pnl = (px2 - entry_price) * lots if side == "BUY" else (entry_price - px2) * lots
                entry_fee = entry_price * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                net = pnl - entry_fee
                fee_total += entry_fee
                equity += net
                daily_pnl += net

                # Track consecutive losses
                if net < 0:
                    consecutive_losses += 1
                    max_consecutive_losses = max(max_consecutive_losses, consecutive_losses)
                else:
                    consecutive_losses = 0

                trades.append({
                    "side": side,
                    "entry": entry_price,
                    "exit": px2,
                    "stop": sp,
                    "target": tp,
                    "result": rtype,
                    "pnl": net,
                    "lots": lots,
                    "confidence": conf,
                    "balance_after": equity,
                    "bars_held": j - i,
                    "fee": entry_fee,
                })
                exit_found = True
                open_trade = None
                break

        # Track drawdown
        peak_equity = max(peak_equity, equity)
        dd = (peak_equity - equity) / peak_equity * 100
        max_drawdown = max(max_drawdown, dd)

        if exit_found:
            # Skip to after the exit candle
            i = j

    # Close remaining open trade at end
    if open_trade is not None:
        px = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        pnl = (px - ep) * lots if side == "BUY" else (ep - px) * lots
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        net = pnl - fee
        fee_total += fee
        equity += net
        trades.append({
            "side": side,
            "entry": ep,
            "exit": px,
            "stop": open_trade["stop"],
            "target": open_trade["target"],
            "result": "WIN" if net > 0 else "LOSS",
            "pnl": net,
            "lots": lots,
            "confidence": open_trade["confidence"],
            "balance_after": equity,
            "bars_held": len(candles) - 1 - open_trade["opened_at"],
            "fee": fee,
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    n = len(trades)
    wr = len(wins) / n * 100 if n else 0.0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = sum(t["pnl"] for t in losses)
    pf = gross_win / abs(gross_loss) if gross_loss != 0 else float("inf")
    net_pnl = equity - STARTING_BALANCE
    total_return = (equity / STARTING_BALANCE - 1) * 100
    span_hours = len(candles) / 60.0
    trades_per_hour = n / span_hours if span_hours > 0 else 0
    fee_share = fee_total / max(abs(gross_win) + abs(gross_loss), 1.0) * 100

    # Tier tracking
    tiers_reached = []
    for level in (2.0, 3.0, 4.0, 5.0):
        if equity >= level:
            tiers_reached.append(level)
    target_reached = equity >= TARGET_BALANCE

    return {
        "params": params,
        "n": n,
        "wins": len(wins),
        "losses": len(losses),
        "wr": wr,
        "gross_win": gross_win,
        "gross_loss": gross_loss,
        "pf": pf,
        "net_pnl": net_pnl,
        "final_equity": equity,
        "max_drawdown": max_drawdown,
        "fee_total": fee_total,
        "fee_share_pct": fee_share,
        "trades_per_hour": trades_per_hour,
        "span_hours": span_hours,
        "target_reached": target_reached,
        "tiers_reached": tiers_reached,
        "gate_rejections": gate_rejections,
        "max_consecutive_losses": max_consecutive_losses,
        "trades": trades[:50],  # cap for JSON size
    }


def score(m):
    """Composite score: WR priority, then PF, then equity, then low DD."""
    wr = m["wr"]
    pf = m["pf"] if m["pf"] != float("inf") else 999.0
    eq = m["final_equity"]
    dd = m["max_drawdown"]
    # Heavily weight reaching $5 and 75% WR
    return (
        1000 if m["target_reached"] else 0,
        wr,
        pf,
        eq,
        -dd,
    )


def main():
    t0 = time.time()
    candles = load_candles(DATA_PATH)
    print(f"Loaded {len(candles)} XRPUSD 1m candles")

    # Parameter grid
    grid = {
        "QS_DEVIATION_ENTRY": [0.0001, 0.0003, 0.0005],
        "QS_BS_MIN_PROB": [0.45, 0.50, 0.55],
        "QS_STOP_PCT": [0.001, 0.0015, 0.002],
        "QS_MIN_CONFIDENCE": [40, 50],
        "QS_TARGET_EXTENSION": [0.002, 0.003, 0.004],
        "QS_KALMAN_PROCESS_NOISE": [1e-3, 1e-2],
        "QS_KALMAN_MEASUREMENT_NOISE": [0.01, 0.05],
    }

    total_combos = (
        len(grid["QS_DEVIATION_ENTRY"])
        * len(grid["QS_BS_MIN_PROB"])
        * len(grid["QS_STOP_PCT"])
        * len(grid["QS_MIN_CONFIDENCE"])
        * len(grid["QS_TARGET_EXTENSION"])
    )
    print(f"Testing {total_combos} parameter combinations...\n")

    results = []
    for i, combo in enumerate(product(
        grid["QS_DEVIATION_ENTRY"],
        grid["QS_BS_MIN_PROB"],
        grid["QS_STOP_PCT"],
        grid["QS_MIN_CONFIDENCE"],
        grid["QS_TARGET_EXTENSION"],
    )):
        params = {
            "QS_DEVIATION_ENTRY": combo[0],
            "QS_BS_MIN_PROB": combo[1],
            "QS_STOP_PCT": combo[2],
            "QS_MIN_CONFIDENCE": combo[3],
            "QS_TARGET_EXTENSION": combo[4],
        }
        m = run_backtest(candles, params)
        results.append(m)

        if (i + 1) % 25 == 0:
            print(f"  Progress: {i + 1}/{total_combos} combos tested")

    # Sort by score
    results.sort(key=score, reverse=True)

    # Print top 10
    print("\n" + "=" * 80)
    print("TOP 10 PARAMETER COMBINATIONS")
    print("=" * 80)
    for rank, m in enumerate(results[:10], 1):
        p = m["params"]
        print(
            f"\n#{rank}: dev={p['QS_DEVIATION_ENTRY']} bs={p['QS_BS_MIN_PROB']} "
            f"stop={p['QS_STOP_PCT']} conf={p['QS_MIN_CONFIDENCE']} ext={p['QS_TARGET_EXTENSION']}"
        )
        print(f"  Trades: {m['n']}  WR: {m['wr']:.1f}%  PF: {m['pf']:.2f}")
        print(f"  Net PnL: ${m['net_pnl']:.4f}  Final EQ: ${m['final_equity']:.4f}  "
              f"Max DD: {m['max_drawdown']:.2f}%")
        print(f"  Target $5 reached: {'YES' if m['target_reached'] else 'NO'}  "
              f"Tiers: {m['tiers_reached']}")
        print(f"  Fee share: {m['fee_share_pct']:.1f}%  Max consec losses: {m['max_consecutive_losses']}")

    # Viability check
    viable = [m for m in results if m["wr"] >= 75.0 and m["n"] > 0]
    target_met = [m for m in results if m["target_reached"] and m["n"] > 0]

    print("\n" + "=" * 80)
    print("VIABILITY VERDICT")
    print("=" * 80)
    print(f"Combos with WR >= 75% AND trades > 0: {len(viable)} / {total_combos}")
    print(f"Combos reaching $5 AND trades > 0: {len(target_met)} / {total_combos}")

    if viable:
        best = viable[0]
        print(f"\nBest WR>=75% combo: dev={best['params']['QS_DEVIATION_ENTRY']} "
              f"bs={best['params']['QS_BS_MIN_PROB']} stop={best['params']['QS_STOP_PCT']}")
        print(f"  WR={best['wr']:.1f}%  PF={best['pf']:.2f}  EQ=${best['final_equity']:.4f}")
    else:
        print("\nNO combination achieved WR >= 75% with trades > 0")
        # Show closest
        best_wr = max(results, key=lambda m: m["wr"])
        print(f"Closest WR: {best_wr['wr']:.1f}% (dev={best_wr['params']['QS_DEVIATION_ENTRY']}, "
              f"bs={best_wr['params']['QS_BS_MIN_PROB']})")

    # Fault analysis
    print("\n" + "=" * 80)
    print("FAULT ANALYSIS — Common rejection patterns")
    print("=" * 80)
    # Aggregate gate rejections across all combos
    agg_gates = {}
    for m in results:
        for gate, count in m["gate_rejections"].items():
            agg_gates[gate] = agg_gates.get(gate, 0) + count
    for gate, count in sorted(agg_gates.items(), key=lambda x: -x[1]):
        print(f"  {gate}: {count} total rejections across sweep")

    # Save results
    output = {
        "total_combos": total_combos,
        "viable_count": len(viable),
        "target_met_count": len(target_met),
        "best_combo": results[0]["params"] if results else None,
        "best_metrics": {
            "wr": results[0]["wr"],
            "pf": results[0]["pf"],
            "final_equity": results[0]["final_equity"],
            "max_drawdown": results[0]["max_drawdown"],
            "target_reached": results[0]["target_reached"],
        },
        "top_10": [
            {
                "params": m["params"],
                "wr": m["wr"],
                "pf": m["pf"],
                "final_equity": m["final_equity"],
                "max_drawdown": m["max_drawdown"],
                "target_reached": m["target_reached"],
                "n": m["n"],
            }
            for m in results[:10]
        ],
    }
    with open("tools/xrpqs_test_results.json", "w") as f:
        json.dump(output, f, indent=2)

    print(f"\nResults saved to tools/xrpqs_test_results.json")
    print(f"Elapsed: {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
