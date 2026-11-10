#!/usr/bin/env python3
"""
XRP Quantum Scalper — parameter sensitivity + achievability sweep.

Replicates the strategy's setup metrics per candle (deviation, jump risk,
sigma, BS/jump-adjusted barrier probability at the 0.30% stop geometry),
then for a parameter grid admits setups passing all gates and forward-
simulates each to win/loss/timeout. Reports trade count, win rate, avg R.

Usage:
    python tools/xrpqs_param_sweep.py
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import (
    QS_DEVIATION_ENTRY, QS_BS_MIN_PROB, QS_MERTON_MAX_RISK,
    QS_MIN_CONFIDENCE, QS_STOP_PCT, QS_SL_R, QS_DEVIATION_EXIT,
    QS_LEVERAGE, QS_MAX_HOLD_MINUTES, QS_MIN_LOTS, QS_MAKER_FEE_RATE,
)
from strategy.xrp_scalp.indicators.kalman import KalmanFilter
from strategy.xrp_scalp.indicators.merton import MertonJumpDiffusion
from strategy.xrp_scalp.indicators.black_scholes import BlackScholesScalp
from config.instruments import FEE_GST_MULTIPLIER

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANDLE_PATH = os.path.join(ROOT, "data", "candles", "XRPUSD", "1m.json")

QS_KALMAN_PROCESS_NOISE = 1e-4
QS_KALMAN_MEASUREMENT_NOISE = 0.01
QS_MERTON_HORIZON = 30.0
QS_MR_SPEED = 0.20
FIXED_STOP_PCT = QS_STOP_PCT  # geometry held fixed for the sweep


def load_candles(path):
    with open(path) as f:
        return json.load(f)


def build_setups(candles):
    """Run indicators once, record raw per-candle setup metrics."""
    kf = KalmanFilter(process_noise=QS_KALMAN_PROCESS_NOISE,
                      measurement_noise=QS_KALMAN_MEASUREMENT_NOISE)
    bs = BlackScholesScalp()
    merton = MertonJumpDiffusion()
    _closes = deque(maxlen=200)
    _highs = deque(maxlen=200)
    _lows = deque(maxlen=200)
    _rets = deque(maxlen=200)

    setups = []
    for i, c in enumerate(candles):
        close = float(c["close"])
        high = float(c.get("high", close))
        low = float(c.get("low", close))
        _closes.append(close)
        _highs.append(high)
        _lows.append(low)
        if len(_closes) > 1:
            _rets.append(math.log(close / float(candles[i - 1]["close"])))

        rec = {"index": i, "close": close, "stage": None}
        if len(candles) < 60:
            rec["stage"] = "gate1"
            setups.append(rec)
            continue

        fv, _ = kf.update(close)

        def atr():
            if len(_closes) < 15:
                return None
            cl = list(_closes); hi = list(_highs); lo = list(_lows)
            trs = [max(hi[k]-lo[k], abs(hi[k]-cl[k-1]), abs(lo[k]-cl[k-1]))
                   for k in range(1, len(cl))]
            return sum(trs[-14:]) / 14 if trs else None

        atr_v = atr() or close * 0.002
        atr_pct = atr_v / close
        rec["atr_pct"] = atr_pct
        rec["gate2"] = 0.0001 <= atr_pct <= 0.008
        if not rec["gate2"]:
            setups.append(rec)
            continue

        deviation = (close - fv) / fv if fv > 0 else 0.0
        deviation_atr = deviation / atr_pct if atr_pct > 0 else 0.0
        rec["deviation"] = deviation
        rec["deviation_atr"] = deviation_atr
        rec["fv"] = fv

        if len(_rets) > 1:
            merton.update(_rets[-1])
        jump_risk = merton.jump_risk_score(QS_MERTON_HORIZON)
        rec["jump_risk"] = jump_risk

        # Geometry at FIXED_STOP_PCT (0.30%), side-agnostic for now
        sigma = max(merton._snapshot().get("sigma", atr_pct), 0.0003)
        rec["sigma"] = sigma
        stop_distance_pct = max(FIXED_STOP_PCT, QS_SL_R * sigma)
        stop_distance = stop_distance_pct * close
        rec["stop_distance_pct"] = stop_distance_pct

        # BS + jump-adjusted probability for both possible sides
        mr_drift = -deviation * (QS_MR_SPEED / 60.0)
        for side in ("BUY", "SELL"):
            target = fv
            if side == "BUY" and target <= close:
                target = close * (1.0 + QS_DEVIATION_EXIT)
            if side == "SELL" and target >= close:
                target = close * (1.0 - QS_DEVIATION_EXIT)
            stop = close - stop_distance if side == "BUY" else close + stop_distance
            bs_prob = bs.hit_probability(close, target, stop, sigma,
                                         time_horizon_minutes=int(QS_MERTON_HORIZON),
                                         drift=mr_drift)
            jap = merton.jump_adjusted_barrier_probability(bs_prob, side,
                                                           QS_MERTON_HORIZON)
            rec[f"bs_prob_{side}"] = bs_prob
            rec[f"jap_{side}"] = jap

        # Confidence (uses jump_adj prob of the deviation-implied side)
        side_hint = "BUY" if deviation <= 0 else "SELL"
        jap = rec[f"jap_{side_hint}"]
        conf = (50 + min(20, abs(deviation_atr) * 20)
                + int((jap - 0.5) * 60) + int((1.0 - jump_risk / 100.0) * 10) + 5)
        rec["confidence"] = max(0, min(95, conf))

        setups.append(rec)
    return setups


def forward_simulate(setups, candles, params):
    dev_entry = params["dev_entry"]
    bs_min = params["bs_min"]
    mert_max = params["mert_max"]
    min_conf = params["min_conf"]
    n_candles = len(candles)
    results = []
    for rec in setups:
        if rec.get("stage") == "gate1":
            continue
        if not rec.get("gate2"):
            continue
        deviation = rec["deviation"]
        # gate 6: deviation entry (param)
        if abs(deviation) < dev_entry:
            continue
        side = "BUY" if deviation < 0 else "SELL"
        # gate 5: merton (param)
        if rec["jump_risk"] > mert_max:
            continue
        bs_prob = rec[f"bs_prob_{side}"]
        jap = rec[f"jap_{side}"]
        # gate 8: BS floor (param)
        if jap < bs_min:
            continue
        # gate 9: fee share (fixed stop geometry)
        notional = rec["close"] * QS_MIN_LOTS
        entry_fee = notional * QS_MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        risk_distance = rec["stop_distance_pct"] * rec["close"]
        risk_amount = risk_distance * QS_MIN_LOTS
        fee_share = entry_fee / risk_amount if risk_amount > 0 else 1.0
        if fee_share > 0.20:
            continue
        # gate 10: liquidation (fixed 0.30% < 0.8% at 100x) -> always pass
        # gate 11: confidence (param)
        conf = rec["confidence"]
        if conf < min_conf:
            continue

        # Admitted -> forward simulate
        entry = rec["close"]
        sigma = rec["sigma"]
        stop_distance_pct = rec["stop_distance_pct"]
        stop_distance = stop_distance_pct * entry
        stop = entry - stop_distance if side == "BUY" else entry + stop_distance
        target = rec["fv"]
        if side == "BUY" and target <= entry:
            target = entry * (1.0 + QS_DEVIATION_EXIT)
        if side == "SELL" and target >= entry:
            target = entry * (1.0 - QS_DEVIATION_EXIT)
        risk_distance = abs(entry - stop)
        outcome = "time"
        start = rec["index"] + 1
        end = min(start + QS_MAX_HOLD_MINUTES, n_candles)
        for j in range(start, end):
            px = float(candles[j]["close"])
            if side == "BUY":
                if px >= target:
                    outcome = "win"; break
                if px <= stop:
                    outcome = "loss"; break
            else:
                if px <= target:
                    outcome = "win"; break
                if px >= stop:
                    outcome = "loss"; break
        if outcome == "time":
            px = float(candles[min(end - 1, n_candles - 1)]["close"])
            r = (px - entry) / risk_distance if side == "BUY" else (entry - px) / risk_distance
            outcome = "win" if r > 0 else ("loss" if r < 0 else "flat")
        target_R = (target - entry) / risk_distance if side == "BUY" else (entry - target) / risk_distance
        results.append({
            "index": rec["index"], "side": side, "outcome": outcome,
            "confidence": conf, "deviation_pct": abs(deviation) * 100.0,
            "bs_prob": jap, "jump_risk": rec["jump_risk"],
            "target_R": target_R, "stop_distance_pct": stop_distance_pct,
        })
    return results


def summarize(results, label):
    n = len(results)
    if n == 0:
        print(f"  {label}: 0 trades")
        return None, 0
    wins = [r for r in results if r["outcome"] == "win"]
    losses = [r for r in results if r["outcome"] == "loss"]
    wr = len(wins) / n * 100.0
    avg_win_r = sum(r["target_R"] for r in wins) / len(wins) if wins else 0.0
    avg_loss_r = sum(-r["target_R"] for r in losses) / len(losses) if losses else 0.0
    avg_r = sum((r["target_R"] if r["outcome"] == "win" else -r["target_R"])
                for r in results) / n
    print(f"  {label}: trades={n} wins={len(wins)} losses={len(losses)} "
          f"WR={wr:.2f}% avgWinR={avg_win_r:+.3f} avgLossR={-avg_loss_r:+.3f} "
          f"avgR={avg_r:+.3f}")
    return wr, n


def main():
    candles = load_candles(CANDLE_PATH)
    n = len(candles)
    print(f"Candles: {n}")
    setups = build_setups(candles)

    side_determined = [s for s in setups if s.get("deviation") is not None
                       and abs(s["deviation"]) > 0 and s.get("gate2")]
    devs = sorted(abs(s["deviation"]) * 100.0 for s in side_determined)
    print(f"\nPost-volatility candles with a deviation direction: {len(devs)}")
    if devs:
        import statistics
        for pct in [50, 80, 90, 95, 99]:
            v = devs[max(0, int(len(devs) * pct / 100) - 1)]
            print(f"  p{pct} |deviation|: {v:.3f}%")
        for th in [0.05, 0.1, 0.15, 0.2, 0.3, 0.5]:
            ge = sum(1 for d in devs if d >= th)
            print(f"  >= {th:.2f}% deviation: {ge} ({ge/len(devs)*100:.1f}%)")

    cur = {"dev_entry": QS_DEVIATION_ENTRY, "bs_min": QS_BS_MIN_PROB,
           "mert_max": QS_MERTON_MAX_RISK, "min_conf": QS_MIN_CONFIDENCE}
    print("\n== Current parameters ==")
    res_cur = forward_simulate(setups, candles, cur)
    summarize(res_cur, "current")

    print("\n== Parameter sweep (WR / trades / avgR) ==")
    print(f"  {'dev_entry':<10} {'bs_min':<8} {'mert_max':<9} {'min_conf':<9} "
          f"{'trades':>7} {'WR':>7} {'avgR':>7}")
    best = None
    for dev_entry in [0.0005, 0.001, 0.0015, 0.002]:
        for bs_min in [0.55, 0.60, 0.65, 0.70]:
            for mert_max in [40.0, 55.0, 70.0, 90.0]:
                for min_conf in [50, 65]:
                    p = {"dev_entry": dev_entry, "bs_min": bs_min,
                         "mert_max": mert_max, "min_conf": min_conf}
                    res = forward_simulate(setups, candles, p)
                    wr, nt = summarize(res, "")
                    if wr is None:
                        continue
                    if best is None or (wr, nt) > (best[0], best[1]):
                        best = (wr, nt, p)
    if best:
        wr, nt, p = best
        print(f"\nBEST (max WR, then trades): dev_entry={p['dev_entry']*100:.2f}%  "
              f"bs_min={p['bs_min']}  mert_max={p['mert_max']}  "
              f"min_conf={p['min_conf']}  -> WR={wr:.2f}% trades={nt}")


if __name__ == "__main__":
    main()
