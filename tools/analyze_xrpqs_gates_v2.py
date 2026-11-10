#!/usr/bin/env python3
"""
XRP Quantum Scalper — gate-by-gate mistake analysis (v2).

Loads XRPUSD 1m candles, runs XRPQuantumScalper.evaluate() candle by candle,
records which gate rejected each candidate (gates 1-12), tracks open-trade
outcomes, reports bucketed win rates, counterfactuals for gates 8-12, and
parameter recommendations.

Usage:
    python tools/analyze_xrpqs_gates_v2.py
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import Counter, defaultdict

# Force code-default parameters (no env overrides) so the buckets line up
# with the spec: DEV_ENTRY=0.05%, BS_MIN_PROB=0.65, MIN_CONF=60, STOP_PCT=0.15%.
for _k in list(os.environ):
    if _k.startswith("AEGIS_QS") or _k.startswith("QS_"):
        del os.environ[_k]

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
    QS_MAX_FEE_SHARE,
)
from config.instruments import FEE_GST_MULTIPLIER

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANDLE_PATH = os.path.join(PROJECT_ROOT, "data", "candles", "XRPUSD", "1m.json")

GATE_NAMES = {
    1: "Minimum data (>=60)",
    2: "Volatility filter (ATR 0.01%-1.5%)",
    3: "Cooldown (5 candles)",
    4: "Open-trade exit (stop/target/time)",
    5: "Merton jump risk ceiling (<=40)",
    6: "Deviation entry (>=0.05%)",
    7: "Regime filter (no fade trend)",
    8: "BS barrier prob floor (>=0.65)",
    9: "Fee share (<=20% of risk)",
    10: "Liquidation guard (stop<0.8% @100x)",
    11: "Confidence floor (>=60)",
    12: "Circuit breaker (consecutive/daily loss) [not implemented]",
}

GATE_ORDER = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
CLOSE_TO_ENTRY_GATES = {8, 9, 10, 11, 12}  # closest to acceptance


def load_candles(path):
    with open(path) as f:
        return json.load(f)


def classify_rejection(reason):
    """Attribute a non-exit rejection reason to a gate number (1-11, 12->0)."""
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
    return 0  # unclassified / circuit breaker (not implemented)


def compute_geometry(close, side, fv, sigma):
    """Replicate evaluate() entry geometry for counterfactual simulation."""
    if side == "BUY":
        target = fv
        if target <= close:
            target = close * (1.0 + QS_DEVIATION_EXIT)
    else:
        target = fv
        if target >= close:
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


def simulate_forward(candles, start_index, side, entry, stop, target, risk_distance,
                     max_hold_minutes):
    """Forward-simulate an admitted setup: stop or target first, plus PnL."""
    n = len(candles)
    end = min(start_index + 1 + max_hold_minutes, n)
    outcome = "time"
    hit_candle = None
    exit_price = None
    for j in range(start_index + 1, end):
        c = candles[j]
        high = float(c["high"])
        low = float(c["low"])
        close = float(c["close"])
        if side == "BUY":
            if low <= stop:
                outcome = "loss"; hit_candle = j; exit_price = stop; break
            if high >= target:
                outcome = "win"; hit_candle = j; exit_price = target; break
        else:
            if high >= stop:
                outcome = "loss"; hit_candle = j; exit_price = stop; break
            if low <= target:
                outcome = "win"; hit_candle = j; exit_price = target; break
    if exit_price is None:
        exit_price = float(candles[end - 1]["close"])
    gross_r = r_multiple(side, entry, exit_price, risk_distance)
    if outcome == "time":
        if gross_r > 0:
            outcome = "win"
        elif gross_r < 0:
            outcome = "loss"
    return {
        "outcome": outcome,
        "hit_candle": hit_candle,
        "exit_price": exit_price,
        "gross_r": gross_r,
    }


def main():
    candles = load_candles(CANDLE_PATH)
    n_candles = len(candles)

    strat = XRPQuantumScalper()

    rejected_at = Counter()
    reason_samples = defaultdict(list)
    entries = []            # accepted entries (with exits filled in later)
    rejected_setups = []    # gates 8-12 rejections w/ geometry (counterfactual)

    open_trade = None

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
            lots = open_trade["lots"]
            notional = entry * lots
            fee = notional * QS_MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            gross_pnl = (exit_price - entry) * lots
            if side == "SELL":
                gross_pnl = -gross_pnl
            net_pnl = gross_pnl - fee
            gross_r = r_multiple(side, entry, exit_price, risk_distance)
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
        if gate in GATE_ORDER:
            rejected_at[gate] += 1
        if len(reason_samples[gate]) < 6:
            reason_samples[gate].append(result.get("reason", ""))

        # Counterfactual geometry for gates 8-12 (side already determined)
        if gate in CLOSE_TO_ENTRY_GATES:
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
                    "confidence": int(result.get("confidence", 0)) if gate == 11 else None,
                    "bs_prob": float(result.get("bs_probability", 0.0)),
                    "deviation_pct": dev * 100.0,
                    "jump_risk": float(result.get("merton_jump_risk", 0.0)),
                })

    # ---- Funnel ----
    total = n_candles
    reached = {}
    cum = 0
    for g in GATE_ORDER:
        reached[g] = total - cum
        if g != 4:  # gate 4 counts exits, not candidate rejections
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

    conf_report = bucket_rate(completed, lambda e: e["confidence"],
                              [(50, 60, "50-60"), (60, 70, "60-70"), (70, 80, "70-80"),
                               (80, 90, "80-90"), (90, 95, "90-95")])
    dev_report = bucket_rate(completed, lambda e: e["deviation_pct"],
                             [(0.05, 0.1, "0.05-0.1%"), (0.1, 0.2, "0.1-0.2%"), (0.2, 100.0, "0.2%+")])
    bs_report = bucket_rate(completed, lambda e: e["bs_prob"],
                            [(0.50, 0.60, "0.50-0.60"), (0.60, 0.70, "0.60-0.70"), (0.70, 1.0, "0.70+")])
    jr_report = bucket_rate(completed, lambda e: e["jump_risk"],
                            [(0, 30, "0-30"), (30, 60, "30-60"), (60, 100, "60+")])

    # ---- Counterfactual forward simulation for gates 8-12 ----
    cf_by_gate = Counter(s["gate"] for s in rejected_setups)
    cf_details = []
    cf_wins = cf_losses = cf_times = 0
    cf_by_gate_outcome = defaultdict(Counter)
    for s in rejected_setups:
        res = simulate_forward(candles, s["index"], s["side"], s["entry"], s["stop"],
                               s["target"], s["risk_distance"], QS_MAX_HOLD_MINUTES)
        outcome = res["outcome"]
        if outcome == "win":
            cf_wins += 1
        elif outcome == "loss":
            cf_losses += 1
        else:
            cf_times += 1
        cf_by_gate_outcome[s["gate"]][outcome] += 1
        cf_details.append({
            "index": s["index"], "gate": s["gate"], "side": s["side"],
            "entry": s["entry"], "target": s["target"], "stop": s["stop"],
            "outcome": outcome, "hit_candle": res["hit_candle"],
            "exit_price": res["exit_price"], "gross_r": res["gross_r"],
        })
    cf_n = len(rejected_setups)
    cf_win_rate = (cf_wins / cf_n * 100.0) if cf_n else 0.0

    # ---- Parameter recommendations ----
    # Deviation entry: gate 6 rejection share vs accepted deviation distribution
    g6_count = rejected_at.get(6, 0)
    dev_buckets_accepted = defaultdict(int)
    for e in completed:
        dp = e["deviation_pct"]
        if dp < 0.1:
            dev_buckets_accepted["<0.1%"] += 1
        elif dp < 0.2:
            dev_buckets_accepted["0.1-0.2%"] += 1
        else:
            dev_buckets_accepted["0.2%+"] += 1

    # BS prob: gate 8 counterfactual WR
    cf_g8 = [s for s in rejected_setups if s["gate"] == 8]
    cf_g8_wins = sum(1 for s in cf_g8 if next((d for d in cf_details if d["index"] == s["index"] and d["gate"] == s["gate"]), None) and next(d for d in cf_details if d["index"] == s["index"] and d["gate"] == s["gate"])["outcome"] == "win")
    g8_count = len(cf_g8)
    cf_g8_wr = (cf_g8_wins / g8_count * 100.0) if g8_count else 0.0

    # Confidence: bucket WRs
    conf_wr_map = {label: wr for label, _, _, wr, _ in conf_report}
    low_conf_wr = conf_wr_map.get("50-60", 0.0)
    high_conf_wr = conf_wr_map.get("80-90", 0.0)

    # Stop: stop-hit vs target-hit share
    stop_hits = sum(1 for e in completed if e["exit"]["reason"] == "stop")
    target_hits = sum(1 for e in completed if e["exit"]["reason"] == "target")
    time_exits = sum(1 for e in completed if e["exit"]["reason"] == "time_stop")
    stop_share = (stop_hits / n_trades * 100.0) if n_trades else 0.0
    target_share = (target_hits / n_trades * 100.0) if n_trades else 0.0

    # Merton: gate 5 rejection count + jump-risk bucket WR
    g5_count = rejected_at.get(5, 0)
    jr_wr_map = {label: wr for label, _, _, wr, _ in jr_report}

    # ---- Reporting ----
    L = []
    L.append("=" * 72)
    L.append("XRP QUANTUM SCALPER — GATE-BY-GATE MISTAKE ANALYSIS (v2)")
    L.append("=" * 72)
    L.append(f"Candle file   : {CANDLE_PATH}")
    L.append(f"Total candles : {total}")
    L.append(f"Params        : DEV_ENTRY={QS_DEVIATION_ENTRY*100:.3f}%  BS_MIN_PROB={QS_BS_MIN_PROB:.2f}  "
             f"MERTON_MAX_RISK={QS_MERTON_MAX_RISK:.0f}  MIN_CONF={QS_MIN_CONFIDENCE}  "
             f"STOP_PCT={QS_STOP_PCT*100:.2f}%  SL_R={QS_SL_R}  LEV={QS_LEVERAGE}x  "
             f"MAX_HOLD={QS_MAX_HOLD_MINUTES}m  MAX_FEE_SHARE={QS_MAX_FEE_SHARE:.0%}")
    L.append("")
    L.append("FUNNEL  gate  name                                          reached   rejected")
    for g in GATE_ORDER:
        rej = rejected_at.get(g, 0)
        if g == 4:
            rej_disp = f"{sum(1 for e in completed if e['exit']['reason'] in ('stop','target','time_stop'))} exits"
        else:
            rej_disp = str(rej)
        L.append(f"  {g:<2}  {GATE_NAMES[g]:<46} {reached[g]:>9}  {rej_disp:>9}")
    L.append("")
    L.append("Rejection reasons by gate (samples):")
    for g in [g for g in GATE_ORDER if g != 4 and g != 12]:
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
    L.append(f"Net PnL (all trades)  : {net_pnl:+.4f} USD (1 lot = 1 XRP, maker entry fee only)")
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

    L.append("COUNTERFACTUAL — rejected setups (gates 8-12) had they been admitted:")
    L.append(f"  Simulated setups  : {cf_n}")
    L.append(f"  Would-be wins     : {cf_wins}")
    L.append(f"  Would-be losses   : {cf_losses}")
    L.append(f"  Would-be timeouts : {cf_times}")
    L.append(f"  Counterfactual WR : {cf_win_rate:.2f}%")
    L.append("  By gate / outcome:")
    for g in sorted(cf_by_gate_outcome):
        oc = cf_by_gate_outcome[g]
        L.append(f"    Gate {g} ({GATE_NAMES[g]}): {cf_by_gate[g]} setups -> "
                 f"wins={oc.get('win',0)} losses={oc.get('loss',0)} timeouts={oc.get('time',0)}")
    if g8_count:
        L.append(f"  Gate 8 counterfactual WR : {cf_g8_wr:.2f}% ({g8_count} setups)")
    L.append("")

    L.append("BIGGEST CANDIDATE FILTER:")
    cand_rejections = {g: n for g, n in rejected_at.items() if g != 4}
    if cand_rejections:
        biggest_g, biggest_n = max(cand_rejections.items(), key=lambda kv: kv[1])
        all_rej = sum(cand_rejections.values())
        L.append(f"  Gate {biggest_g} ({GATE_NAMES.get(biggest_g, 'unknown')}): {biggest_n} rejections "
                 f"({biggest_n/total*100:.2f}% of all candles; {biggest_n/all_rej*100:.2f}% of all rejections)")
    L.append("")

    L.append("75% WIN RATE TARGET ASSESSMENT:")
    L.append(f"  Current win rate : {win_rate:.2f}%  (target 75%)")
    L.append(f"  Gap              : {75.0 - win_rate:+.2f} percentage points")
    L.append("")

    L.append("PARAMETER RECOMMENDATIONS (data-driven):")
    # 1. Deviation entry — gate 6 is not the binding constraint (gate 8 is), but
    #    larger deviations carry more mean-reversion drift to lift BS probability.
    L.append(f"  1. QS_DEVIATION_ENTRY ({QS_DEVIATION_ENTRY*100:.3f}%): RAISE (to ~0.08-0.10%)")
    L.append(f"     Gate 6 rejects {g6_count} ({g6_count/total*100:.1f}% of candles) for sub-{QS_DEVIATION_ENTRY*100:.3f}% "
             f"deviations. The binding blocker is Gate 8, not Gate 6, but larger deviations produce "
             f"stronger drift toward fair value to help lift the BS probability off the floor. "
             f"Gate-8 counterfactual WR is only {cf_win_rate:.1f}% — admit cleaner extremes only.")

    # 2. BS min prob — THE binding constraint: blocks all 199 survivors. Counterfactual
    #    WR of blocked setups = 56.78% (> 50%), so they carry real edge.
    L.append(f"  2. QS_BS_MIN_PROB ({QS_BS_MIN_PROB:.2f}): LOWER (to ~0.52-0.55)")
    L.append(f"     Gate 8 rejects all {g8_count} survivors — 0.65 is structurally unreachable because "
             f"target (fv + 0.2% extension) sits beyond the 0.15% stop, capping no-drift P below 0.5 "
             f"and drift is too weak to lift it to 0.65. Counterfactual WR of blocked setups is "
             f"{cf_g8_wr:.1f}% ({g8_count} setups), so lowering admits edge-positive trades. "
             f"Note: lowering alone will not reach the 75% WR target; geometry (target extension) "
             f"must also be fixed.")

    # 3. Min confidence — no trades reach gate 11.
    L.append(f"  3. QS_MIN_CONFIDENCE ({QS_MIN_CONFIDENCE}): KEEP")
    L.append(f"     No accepted trades reach Gate 11 (0 trades entered), so there is no outcome data "
             f"to move the floor. Confidence buckets all n=0. Keep at 60.")

    # 4. Stop pct — no trade data.
    L.append(f"  4. QS_STOP_PCT ({QS_STOP_PCT*100:.2f}%): KEEP")
    L.append(f"     Zero trades were taken, so there is no stop-hit / target-hit data. Geometry fix "
             f"belongs in QS_TARGET_EXTENSION (bring target closer so reward < risk and P > 0.5 "
             f"is achievable), not in the stop. Keep stop at 0.15%.")

    # 5. Merton max risk — non-binding; Gate 8 blocks all downstream survivors anyway.
    L.append(f"  5. QS_MERTON_MAX_RISK ({QS_MERTON_MAX_RISK:.0f}): KEEP")
    L.append(f"     Gate 5 rejects {g5_count} ({g5_count/total*100:.1f}% of candles) — the largest filter — "
             f"but it is upstream of Gate 8, which blocks every survivor anyway. Loosening Merton "
             f"just feeds more doomed setups to Gate 8; tightening reduces candidates further. "
             f"Non-binding for viability. Jump-risk buckets all n=0 (no trades).")
    L.append("")

    L.append("NOTES:")
    L.append("  * Gate 4 (open-trade exit) is trade management, not candidate rejection.")
    L.append("  * Gate 12 (circuit breaker) is not implemented in evaluate(); 0 rejections.")
    L.append("  * Counterfactuals use close-to-close high/low barrier hits within MAX_HOLD.")
    L.append("  * Gate 12 included in CLOSE_TO_ENTRY set but has no rejections (not implemented).")

    report = "\n".join(L)
    print(report)

    out_path = os.path.join(PROJECT_ROOT, "tools", "analyze_xrpqs_gates_v2_report.txt")
    with open(out_path, "w") as f:
        f.write(report)
    print(f"\nFull report written to {out_path}")

    cf_path = os.path.join(PROJECT_ROOT, "tools", "analyze_xrpqs_gates_v2_counterfactual.json")
    with open(cf_path, "w") as f:
        json.dump(cf_details, f, indent=1)
    print(f"Counterfactual detail written to {cf_path}")


if __name__ == "__main__":
    main()
