#!/usr/bin/env python3
"""
XRP Quantum Scalper — gate-by-gate mistake analysis.

Loads XRPUSD 1m candles, runs XRPQuantumScalper.evaluate() candle by candle,
records which gate rejected each candidate (or that it passed), builds the
funnel, tracks open-trade outcomes, and reports bucketed win rates plus
counterfactuals for rejected setups.

Usage:
    python tools/analyze_xrpqs_gates.py
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import (
    XRPQuantumScalper,
    QS_DEVIATION_ENTRY,
    QS_BS_MIN_PROB,
    QS_MERTON_MAX_RISK,
    QS_MIN_CONFIDENCE,
    QS_STOP_PCT,
    QS_SL_R,
    QS_DEVIATION_EXIT,
    QS_LEVERAGE,
    QS_MAX_HOLD_MINUTES,
    QS_MIN_LOTS,
    QS_MAKER_FEE_RATE,
)
from config.instruments import FEE_GST_MULTIPLIER

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANDLE_PATH = os.path.join(PROJECT_ROOT, "data", "candles", "XRPUSD", "1m.json")

GATE_NAMES = {
    1: "Minimum data (>=60)",
    2: "Volatility filter (ATR 0.01%-0.8%)",
    3: "Cooldown (5 candles)",
    4: "Open-trade exit (stop/target/time)",
    5: "Merton jump risk ceiling (<=40)",
    6: "Deviation entry (>=0.2%)",
    7: "Regime filter (no fade trend)",
    8: "BS barrier prob floor (>=0.70)",
    9: "Fee share (<=20% of risk)",
    10: "Liquidation guard (stop<0.8% @100x)",
    11: "Confidence floor (>=65)",
}


def load_candles(path):
    with open(path) as f:
        return json.load(f)


def classify_rejection(reason):
    """Attribute a non-exit rejection reason to a gate number (1-11)."""
    r = (reason or "")
    if r.startswith("insufficient data"):
        return 1
    if "ATR too" in r:
        return 2
    if r == "cooldown":
        return 3
    if "merton jump risk" in r:
        return 5
    if "deviation" in r and "below entry" in r:
        return 6
    if "fights TRENDING" in r:
        return 7
    if "BS jump-adj prob" in r:
        return 8
    if "fee share" in r:
        return 9
    if r == "zero risk distance" or "Liquidation guard" in r or r.startswith("Margin") or r.startswith("Stop too wide"):
        return 10
    if "confidence" in r and "<" in r:
        return 11
    return 0  # unclassified


def compute_geometry(close, side, fv, sigma):
    """Replicate evaluate() entry geometry for counterfactual simulation."""
    target = fv
    if side == "BUY" and target <= close:
        target = close * (1.0 + QS_DEVIATION_EXIT)
    if side == "SELL" and target >= close:
        target = close * (1.0 - QS_DEVIATION_EXIT)
    stop_distance_pct = max(QS_STOP_PCT, QS_SL_R * sigma)
    stop_distance = stop_distance_pct * close
    stop = close - stop_distance if side == "BUY" else close + stop_distance
    return target, stop, stop_distance


def r_multiple(side, entry, exit_price, risk_distance):
    if risk_distance <= 0:
        return 0.0
    if side == "BUY":
        return (exit_price - entry) / risk_distance
    return (entry - exit_price) / risk_distance


def main():
    candles = load_candles(CANDLE_PATH)
    n_candles = len(candles)

    strat = XRPQuantumScalper()

    rejected_at = Counter()                  # gate -> count (non-exit rejections)
    reason_samples = defaultdict(list)       # gate -> sample reason strings
    completed_exits = []                     # gate-4 exit results with matched entry
    entries = []                             # accepted entries
    rejected_setups = []                     # gates 7-11 rejections w/ geometry (counterfactual)

    open_trade = None                        # currently open trade (dict) for outcome tracking

    for i in range(n_candles):
        analysis = {
            "candles": candles[: i + 1],
            "indicators": {},
            "regime": "",
            "balance": 1.0,
        }
        result = strat.evaluate(analysis)
        close = float(candles[i]["close"])
        ctime = int(candles[i].get("time", i))

        # ---- Gate 4: open-trade exit management ----
        if result.get("exit_reason") is not None and open_trade is not None:
            exit_reason = result["exit_reason"]
            exit_price = float(result.get("exit_price", close))
            entry = open_trade["entry"]
            side = open_trade["side"]
            stop = open_trade["stop"]
            target = open_trade["target"]
            risk_distance = abs(entry - stop)
            gross_r = r_multiple(side, entry, exit_price, risk_distance)
            notional = entry * open_trade["lots"]
            fee = notional * QS_MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            gross_pnl = (exit_price - entry) * open_trade["lots"]
            if side == "SELL":
                gross_pnl = -gross_pnl
            net_pnl = gross_pnl - fee
            win = exit_reason == "target" or (exit_reason == "time_stop" and gross_r > 0)
            loss = exit_reason == "stop" or (exit_reason == "time_stop" and gross_r < 0)
            entries[-1]["exit"] = {
                "reason": exit_reason,
                "exit_price": exit_price,
                "gross_r": gross_r,
                "net_pnl": net_pnl,
                "win": win,
                "loss": loss,
                "candle_index": i,
                "hold_candles": i - open_trade["opened_at_index"],
            }
            open_trade = None
            continue

        # ---- Valid entry (passed all gates) ----
        if result.get("valid"):
            side = result["side"]
            stop = float(result["structural_sl"])
            target = float(result["structural_tp"])
            conf = int(result["confidence"])
            bs_prob = float(result.get("bs_probability", 0.0))
            deviation = float(result.get("kalman_deviation", 0.0))
            jump_risk = float(result.get("merton_jump_risk", 0.0))
            lots = float(result.get("lots", QS_MIN_LOTS))
            rec = {
                "index": i,
                "time": ctime,
                "side": side,
                "entry": close,
                "stop": stop,
                "target": target,
                "confidence": conf,
                "bs_prob": bs_prob,
                "deviation": deviation,
                "deviation_pct": deviation * 100.0,
                "jump_risk": jump_risk,
                "lots": lots,
                "opened_at_index": i,
            }
            entries.append(rec)
            open_trade = rec
            continue

        # ---- Rejection (non-exit): attribute to a gate ----
        gate = classify_rejection(result.get("reason", ""))
        rejected_at[gate] += 1
        if len(reason_samples[gate]) < 6:
            reason_samples[gate].append(result.get("reason", ""))

        # Counterfactual geometry for gates 7-11 (side already determined)
        if gate in (7, 8, 9, 10, 11):
            fv, _ = strat.kf.state()
            snap = strat.merton._snapshot()
            sigma = max(snap.get("sigma", 0.0003), 0.0003)
            dev = (close - fv) / fv if fv > 0 else 0.0
            if dev <= -QS_DEVIATION_ENTRY:
                side = "BUY"
            elif dev >= QS_DEVIATION_ENTRY:
                side = "SELL"
            else:
                side = None
            if side is not None:
                target, stop, risk_distance = compute_geometry(close, side, fv, sigma)
                rejected_setups.append({
                    "index": i,
                    "time": ctime,
                    "gate": gate,
                    "side": side,
                    "entry": close,
                    "stop": stop,
                    "target": target,
                    "risk_distance": risk_distance,
                    "confidence": int(result.get("confidence", 0)),
                    "bs_prob": float(result.get("bs_probability", 0.0)),
                    "deviation_pct": dev * 100.0,
                    "jump_risk": float(result.get("merton_jump_risk", 0.0)),
                })

    # ---- Funnel ----
    total = n_candles
    all_rejections = sum(rejected_at.values())
    reached = {}
    cum = 0
    for g in range(1, 12):
        reached[g] = total - cum
        cum += rejected_at.get(g, 0)

    # ---- Trade outcomes ----
    completed = [e for e in entries if "exit" in e]
    still_open = [e for e in entries if "exit" not in e]
    wins = [e for e in completed if e["exit"]["win"]]
    losses = [e for e in completed if e["exit"]["loss"]]
    flat = [e for e in completed if not e["exit"]["win"] and not e["exit"]["loss"]]
    n_trades = len(completed)
    n_wins = len(wins)
    n_losses = len(losses)
    win_rate = (n_wins / n_trades * 100.0) if n_trades else 0.0

    win_rs = [e["exit"]["gross_r"] for e in wins]
    loss_rs = [e["exit"]["gross_r"] for e in losses]
    avg_win_r = sum(win_rs) / len(win_rs) if win_rs else 0.0
    avg_loss_r = sum(loss_rs) / len(loss_rs) if loss_rs else 0.0
    avg_r = (sum(e["exit"]["gross_r"] for e in completed) / n_trades) if n_trades else 0.0
    net_pnl = sum(e["exit"]["net_pnl"] for e in completed)
    exit_reasons = Counter(e["exit"]["reason"] for e in completed)

    # ---- Bucketed win rates ----
    def bucket_rate(items, keyfn, buckets):
        out = []
        for lo, hi, label in buckets:
            subset = [e for e in items if lo <= keyfn(e) < hi]
            if not subset:
                out.append((label, 0, 0, 0.0, 0.0))
                continue
            w = sum(1 for e in subset if e["exit"]["win"])
            wr = w / len(subset) * 100.0
            avg_r_sub = sum(e["exit"]["gross_r"] for e in subset) / len(subset)
            out.append((label, len(subset), w, wr, avg_r_sub))
        return out

    conf_report = bucket_rate(completed, lambda e: e["confidence"], [(60, 70, "60-70"), (70, 80, "70-80"), (80, 90, "80-90"), (90, 95, "90-95")])
    dev_report = bucket_rate(completed, lambda e: e["deviation_pct"], [(0.2, 0.3, "0.2-0.3%"), (0.3, 0.5, "0.3-0.5%"), (0.5, 100.0, "0.5%+")])
    bs_report = bucket_rate(completed, lambda e: e["bs_prob"], [(0.60, 0.70, "0.60-0.70"), (0.70, 0.80, "0.70-0.80"), (0.80, 1.0, "0.80+")])
    jr_report = bucket_rate(completed, lambda e: e["jump_risk"], [(0, 30, "0-30"), (30, 60, "30-60"), (60, 100, "60+")])

    # ---- Counterfactual forward simulation for rejected setups (gates 7-11) ----
    cf_wins = cf_losses = cf_times = 0
    cf_n = len(rejected_setups)
    cf_details = []
    for s in rejected_setups:
        outcome = "time"
        hit_candle = None
        start = s["index"] + 1
        end = min(start + QS_MAX_HOLD_MINUTES, n_candles)
        for j in range(start, end):
            c = float(candles[j]["close"])
            if s["side"] == "BUY":
                if c >= s["target"]:
                    outcome = "win"; hit_candle = j; break
                if c <= s["stop"]:
                    outcome = "loss"; hit_candle = j; break
            else:
                if c <= s["target"]:
                    outcome = "win"; hit_candle = j; break
                if c >= s["stop"]:
                    outcome = "loss"; hit_candle = j; break
        if outcome == "time":
            c = float(candles[min(end - 1, n_candles - 1)]["close"])
            gross_r = r_multiple(s["side"], s["entry"], c, s["risk_distance"])
            if gross_r > 0:
                outcome = "win"
            elif gross_r < 0:
                outcome = "loss"
        if outcome == "win":
            cf_wins += 1
        elif outcome == "loss":
            cf_losses += 1
        else:
            cf_times += 1
        cf_details.append({
            "index": s["index"], "gate": s["gate"], "side": s["side"],
            "entry": s["entry"], "target": s["target"], "stop": s["stop"],
            "outcome": outcome, "hit_candle": hit_candle,
        })
    cf_win_rate = (cf_wins / cf_n * 100.0) if cf_n else 0.0

    # ---- Reporting ----
    L = []
    L.append("=" * 72)
    L.append("XRP QUANTUM SCALPER — GATE-BY-GATE MISTAKE ANALYSIS")
    L.append("=" * 72)
    L.append(f"Candle file   : {CANDLE_PATH}")
    L.append(f"Total candles : {total}")
    L.append(f"Params        : DEV_ENTRY={QS_DEVIATION_ENTRY*100:.3f}%  BS_MIN_PROB={QS_BS_MIN_PROB:.2f}  "
             f"MERTON_MAX_RISK={QS_MERTON_MAX_RISK:.0f}  MIN_CONF={QS_MIN_CONFIDENCE}  "
             f"STOP_PCT={QS_STOP_PCT*100:.2f}%  SL_R={QS_SL_R}  LEV={QS_LEVERAGE}x  MAX_HOLD={QS_MAX_HOLD_MINUTES}m")
    L.append("")
    L.append("FUNNEL  gate  name                                          reached   rejected  reason")
    for g in range(1, 12):
        rej = rejected_at.get(g, 0)
        L.append(f"  {g:<2}  {GATE_NAMES[g]:<46} {reached[g]:>9}  {rej:>9}")
    L.append("")
    L.append("Rejection reasons by gate (samples):")
    for g in range(1, 12):
        if rejected_at.get(g, 0):
            L.append(f"  Gate {g} ({GATE_NAMES[g]}): {rejected_at[g]} rejections")
            for rs in reason_samples[g]:
                L.append(f"      - {rs}")
    L.append("")
    L.append(f"Valid trades entered  : {n_trades}")
    L.append(f"  Completed (exited)  : {len(completed)}")
    L.append(f"  Still open at end   : {len(still_open)}")
    L.append(f"Wins                  : {n_wins}")
    L.append(f"Losses                : {n_losses}")
    L.append(f"Flat/time-exit        : {len(flat)}")
    L.append(f"Win rate              : {win_rate:.2f}%")
    L.append(f"Avg R per win         : {avg_win_r:+.3f} R")
    L.append(f"Avg R per loss        : {avg_loss_r:+.3f} R")
    L.append(f"Avg R per trade       : {avg_r:+.3f} R")
    L.append(f"Net PnL (all trades)  : {net_pnl:+.4f} USD (1-lot=1 XRP, maker entry fee only)")
    L.append("Exit reasons:")
    for k, v in exit_reasons.most_common():
        L.append(f"  {k:<14} {v}")
    L.append("")

    def bucket_block(title, report):
        L.append(title + ":")
        for label, n, w, wr, ar in report:
            L.append(f"  {label:<9} n={n:<4} wins={w:<4} WR={wr:6.2f}%  avgR={ar:+.3f}")
        L.append("")

    bucket_block("Win rate by confidence bucket", conf_report)
    bucket_block("Win rate by deviation bucket", dev_report)
    bucket_block("Win rate by BS prob bucket", bs_report)
    bucket_block("Win rate by jump risk bucket", jr_report)

    L.append("COUNTERFACTUAL — rejected setups (gates 7-11) had they been admitted:")
    L.append(f"  Simulated setups  : {cf_n}")
    L.append(f"  Would-be wins     : {cf_wins}")
    L.append(f"  Would-be losses   : {cf_losses}")
    L.append(f"  Would-be timeouts : {cf_times}")
    L.append(f"  Counterfactual WR : {cf_win_rate:.2f}%")
    L.append("  By gate:")
    cf_by_gate = Counter(s["gate"] for s in rejected_setups)
    for g in sorted(cf_by_gate):
        L.append(f"    Gate {g} ({GATE_NAMES[g]}): {cf_by_gate[g]}")
    L.append("")

    L.append("BIGGEST FILTER:")
    if rejected_at:
        biggest_g, biggest_n = max(rejected_at.items(), key=lambda kv: kv[1])
        L.append(f"  Gate {biggest_g} ({GATE_NAMES.get(biggest_g, 'unknown')}): {biggest_n} rejections "
                 f"({biggest_n/total*100:.2f}% of all candles; "
                 f"{biggest_n/all_rejections*100:.2f}% of all rejections)")
    L.append("")

    L.append("75% WIN RATE TARGET ASSESSMENT:")
    L.append(f"  Current win rate : {win_rate:.2f}%  (target 75%)")
    L.append(f"  Gap              : {75.0 - win_rate:+.2f} percentage points")
    L.append("")

    report = "\n".join(L)
    print(report)

    out_path = os.path.join(PROJECT_ROOT, "tools", "analyze_xrpqs_gates_report.txt")
    with open(out_path, "w") as f:
        f.write(report)
    print(f"\nFull report written to {out_path}")

    cf_path = os.path.join(PROJECT_ROOT, "tools", "analyze_xrpqs_gates_counterfactual.json")
    with open(cf_path, "w") as f:
        json.dump(cf_details, f, indent=1)
    print(f"Counterfactual detail written to {cf_path}")


if __name__ == "__main__":
    main()
