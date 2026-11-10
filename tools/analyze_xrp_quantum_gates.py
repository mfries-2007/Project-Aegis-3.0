"""
XRP Quantum Scalper — per-gate mistake analysis.

Runs XRPQuantumScalper.evaluate() candle by candle over
data/candles/XRPUSD/1m.json, traces which gate rejects each entry candidate,
builds the rejection funnel, logs accepted trades with outcomes, and runs a
close-based counterfactual for rejected entries (would stop or target have
been hit first had the trade been admitted?).

Mirrors evaluate() gate ordering exactly:
  1 min data, 2 volatility, 3 cooldown, [4 open-trade exit], 5 merton,
  6 deviation, 7 regime, 8 kalman trend, 9 bs prob, 10 fee, 11 liquidation,
  12 confidence.

Two bugs in the real evaluate() are documented and worked around here so the
remaining gates can be exercised:
  * Gate 5 (merton): evaluate() reads jump_risk from
    merton_snap.get("jump_risk_score", 50.0), but _snapshot() never emits
    "jump_risk_score", so jump_risk is stuck at 50.0 and gate 5 rejects
    everything (50 > 40). We use merton.jump_risk_score(horizon) instead.
  * Gate 9 (bs prob): evaluate() calls bs.update(..., drift=drift) but
    update() has no `drift` parameter (TypeError). We call
    bs.hit_probability(..., drift=drift) directly.
"""

from __future__ import annotations

import json
import math
import os
import sys
from collections import Counter, deque

ROOT = r"E:\Project-Aegis 3.0 - Copy"
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from strategy.xrp_scalp.indicators.kalman import KalmanFilter
from strategy.xrp_scalp.indicators.black_scholes import BlackScholesScalp
from strategy.xrp_scalp.indicators.merton import MertonJumpDiffusion
from strategy.xrp_scalp.filters import volatility_filter, liquidation_guard, fee_guard
from strategy.helpers import clamp

CANDLE_PATH = os.path.join(ROOT, "data", "candles", "XRPUSD", "1m.json")

GATE_LABELS = {
    1: "min_data",
    2: "volatility",
    3: "cooldown",
    5: "merton_jump_risk",
    6: "deviation_entry",
    7: "regime_filter",
    8: "kalman_trend_alignment",
    9: "bs_prob_floor",
    10: "fee_guard",
    11: "liquidation_guard",
    12: "confidence_floor",
}
GATE_ORDER = [1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12]

# Baseline parameter defaults (mirror the strategy file)
DEFAULTS = dict(
    QS_KALMAN_PROCESS_NOISE=1e-4,
    QS_KALMAN_MEASUREMENT_NOISE=0.01,
    QS_DEVIATION_ENTRY=1.5,
    QS_DEVIATION_EXIT=0.5,
    QS_BS_MIN_PROB=0.65,
    QS_MERTON_MAX_RISK=40.0,
    QS_MERTON_HORIZON=30.0,
    QS_MIN_CONFIDENCE=80,
    QS_LEVERAGE=20.0,
    QS_MIN_LOTS=1.0,
    QS_TP_R=1.5,
    QS_SL_R=1.0,
    QS_FEE_RATE=0.00059,
    QS_MAX_FEE_SHARE=0.20,
    QS_MAX_HOLD_MINUTES=60,
    QS_COOLDOWN_CANDLES=15,
    QS_MIN_DATA_CANDLES=100,
)


# --------------------------------------------------------------------------- regime
def compute_regimes(candles):
    """Wilder ADX(14) + direction -> TRENDING_BULL / TRENDING_BEAR / RANGE."""
    n = len(candles)
    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    p = 14
    tr = [0.0] * n
    pdm = [0.0] * n
    mdm = [0.0] * n
    for i in range(1, n):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
                    abs(lows[i] - closes[i - 1]))
        pdm[i] = up if (up > down and up > 0) else 0.0
        mdm[i] = down if (down > up and down > 0) else 0.0

    def wilden(x, seed):
        out = [0.0] * n
        s = sum(x[1:seed + 1])
        out[seed] = s
        for i in range(seed + 1, n):
            s = s - s / seed + x[i]
            out[i] = s
        return out

    trs = wilden(tr, p)
    pds = wilden(pdm, p)
    mds = wilden(mdm, p)
    reg = ["RANGE"] * n
    for i in range(p, n):
        if trs[i] <= 0:
            continue
        dpi = 100 * pds[i] / trs[i]
        dmi = 100 * mds[i] / trs[i]
        den = dpi + dmi
        adx = 100 * abs(dpi - dmi) / den if den > 0 else 0.0
        if adx >= 25:
            if closes[i] > closes[i - p]:
                reg[i] = "TRENDING_BULL"
            elif closes[i] < closes[i - p]:
                reg[i] = "TRENDING_BEAR"
    return reg


def atr_of(closes, highs, lows, period=14):
    if len(closes) < period + 1:
        return None
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
             abs(lows[i] - closes[i - 1])) for i in range(1, len(closes))]
    return sum(trs[-period:]) / period if trs else None


def risk_reward(side, entry, stop, target, exit_price):
    risk_dist = abs(entry - stop)
    if risk_dist <= 0:
        return 0.0, False
    r = ((exit_price - entry) if side == "BUY" else (entry - exit_price)) / risk_dist
    return r, r > 0


# --------------------------------------------------------------------------- core run
def run(cfg, candles, regimes, verbose=True):
    N = len(candles)
    kf = KalmanFilter(process_noise=cfg["QS_KALMAN_PROCESS_NOISE"],
                      measurement_noise=cfg["QS_KALMAN_MEASUREMENT_NOISE"])
    bs = BlackScholesScalp()
    merton = MertonJumpDiffusion(minutes_per_candle=1.0)

    maxlen = cfg["QS_MIN_DATA_CANDLES"] + 50
    closes_d = deque(maxlen=maxlen)
    highs_d = deque(maxlen=maxlen)
    lows_d = deque(maxlen=maxlen)
    vols_d = deque(maxlen=maxlen)
    rets_d = deque(maxlen=maxlen)

    last_signal_candle = -999
    open_trade = None

    reached = Counter()
    rejected = Counter()
    reasons = Counter()
    rejection_records = []
    trades = []

    for i in range(N):
        c = candles[i]
        close = float(c["close"])
        high = float(c["high"])
        low = float(c["low"])
        regime = regimes[i]

        # Gate 1: min data
        reached[1] += 1
        if i + 1 < cfg["QS_MIN_DATA_CANDLES"]:
            rejected[1] += 1
            reasons[(1, f"insufficient data ({i + 1} < {cfg['QS_MIN_DATA_CANDLES']})")] += 1
            rejection_records.append({"i": i, "gate": 1, "side": None,
                                      "reason": f"insufficient data ({i + 1} < {cfg['QS_MIN_DATA_CANDLES']})"})
            continue

        closes_d.append(close)
        highs_d.append(high)
        lows_d.append(low)
        vols_d.append(float(c.get("volume", 0.0) or 0.0))
        if len(closes_d) > 1:
            prev_close = float(candles[i - 1]["close"])
            if prev_close > 0:
                rets_d.append(math.log(close / prev_close))

        fv, trend = kf.update(close)
        atr = atr_of(list(closes_d), list(highs_d), list(lows_d), 14)
        if atr is None or atr <= 0:
            atr = close * 0.002
        atr_pct = atr / close if close > 0 else 0.0
        deviation = (close - fv) / fv if fv > 0 else 0.0
        deviation_atr = deviation / atr_pct if atr_pct > 0 else 0.0

        # Gate 2: volatility
        reached[2] += 1
        vol_ok, vol_reason = volatility_filter(
            candles[:i + 1], atr_pct_min=0.0002, atr_pct_max=0.010)
        if not vol_ok:
            rejected[2] += 1
            reasons[(2, vol_reason)] += 1
            rejection_records.append({"i": i, "gate": 2, "side": None, "reason": vol_reason})
            continue

        # Gate 3: cooldown
        reached[3] += 1
        if i - last_signal_candle < cfg["QS_COOLDOWN_CANDLES"]:
            rejected[3] += 1
            reasons[(3, "cooldown")] += 1
            rejection_records.append({"i": i, "gate": 3, "side": None, "reason": "cooldown"})
            continue

        # Gate 4: open-trade exit management
        if open_trade is not None:
            exit_result = _check_exit(close, i, candles, open_trade,
                                      kf, atr, cfg)
            if exit_result is not None:
                exit_reason, exit_price = exit_result
                r, win = risk_reward(open_trade["side"], open_trade["entry"],
                                     open_trade["stop"], open_trade["target"],
                                     exit_price)
                trades.append({
                    "entry_idx": open_trade["opened_at"],
                    "side": open_trade["side"],
                    "entry": open_trade["entry"],
                    "stop": open_trade["stop"],
                    "target": open_trade["target"],
                    "exit": exit_price,
                    "exit_reason": exit_reason,
                    "R": r,
                    "win": win,
                    "confidence": open_trade["confidence"],
                    "deviation_atr": open_trade["deviation_atr"],
                    "bs_prob": open_trade["bs_prob"],
                    "jump_risk": open_trade["jump_risk"],
                })
                open_trade = None
            continue

        # --- entry path ---
        merton_snap = {}
        if len(rets_d) > 1:
            merton_snap = merton.update(rets_d[-1])
        # Workaround bug: evaluate() reads jump_risk from snapshot (never present);
        # use the real jump_risk_score() instead.
        jump_risk = merton.jump_risk_score(cfg["QS_MERTON_HORIZON"])
        try:
            jump_regime = merton.regime_tag()
        except Exception:
            jump_regime = "unknown"

        # Gate 5: merton jump risk
        reached[5] += 1
        if jump_risk > cfg["QS_MERTON_MAX_RISK"]:
            rejected[5] += 1
            reasons[(5, f"merton jump risk {jump_risk:.0f} > {cfg['QS_MERTON_MAX_RISK']:.0f} ({jump_regime})")] += 1
            rejection_records.append({"i": i, "gate": 5, "side": None,
                                      "reason": f"jump_risk={jump_risk:.0f} > {cfg['QS_MERTON_MAX_RISK']:.0f}"})
            continue

        if deviation_atr <= -cfg["QS_DEVIATION_ENTRY"]:
            candidate_side = "BUY"
        elif deviation_atr >= cfg["QS_DEVIATION_ENTRY"]:
            candidate_side = "SELL"
        else:
            candidate_side = None

        # Gate 6: deviation entry
        reached[6] += 1
        if candidate_side is None:
            rejected[6] += 1
            reasons[(6, f"deviation {deviation_atr:.2f} ATR below entry {cfg['QS_DEVIATION_ENTRY']}")] += 1
            rejection_records.append({"i": i, "gate": 6, "side": None,
                                      "reason": f"deviation={deviation_atr:.2f} < {cfg['QS_DEVIATION_ENTRY']}"})
            continue

        # Gate 7: regime filter
        reached[7] += 1
        if regime == "TRENDING_BULL" and candidate_side == "SELL":
            rejected[7] += 1
            reasons[(7, "SELL fights TRENDING_BULL regime")] += 1
            rejection_records.append({"i": i, "gate": 7, "side": candidate_side,
                                      "close": close, "stop": None, "target": None,
                                      "reason": "SELL fights TRENDING_BULL"})
            continue
        if regime == "TRENDING_BEAR" and candidate_side == "BUY":
            rejected[7] += 1
            reasons[(7, "BUY fights TRENDING_BEAR regime")] += 1
            rejection_records.append({"i": i, "gate": 7, "side": candidate_side,
                                      "close": close, "stop": None, "target": None,
                                      "reason": "BUY fights TRENDING_BEAR"})
            continue

        # Gate 8: kalman trend alignment
        reached[8] += 1
        trend_aligned = ((candidate_side == "BUY" and trend > 0) or
                         (candidate_side == "SELL" and trend < 0))
        if not trend_aligned:
            rejected[8] += 1
            reasons[(8, f"Kalman trend {trend:.6f} not aligned with {candidate_side}")] += 1
            rejection_records.append({"i": i, "gate": 8, "side": candidate_side,
                                      "close": close, "stop": None, "target": None,
                                      "reason": f"trend={trend:.6f} not aligned with {candidate_side}"})
            continue

        sigma = max(merton_snap.get("sigma", atr_pct) if merton_snap else atr_pct,
                    0.0005)
        risk_distance = cfg["QS_SL_R"] * sigma * close
        stop = close - risk_distance if candidate_side == "BUY" else close + risk_distance
        target = close + cfg["QS_TP_R"] * risk_distance if candidate_side == "BUY" else close - cfg["QS_TP_R"] * risk_distance
        drift = merton_snap.get("drift_adjust", 0.0) if merton_snap else 0.0
        # Workaround bug: evaluate() calls bs.update(..., drift=drift) which has no
        # `drift` param; use hit_probability directly with drift.
        bs_prob = bs.hit_probability(close, target, stop, sigma,
                                     int(cfg["QS_MERTON_HORIZON"]), drift=drift)
        jump_adj_prob = merton.jump_adjusted_barrier_probability(
            bs_prob, candidate_side, cfg["QS_MERTON_HORIZON"])

        # Gate 9: bs prob floor
        reached[9] += 1
        if jump_adj_prob < cfg["QS_BS_MIN_PROB"]:
            rejected[9] += 1
            reasons[(9, f"BS jump-adj prob {jump_adj_prob:.2%} < floor {cfg['QS_BS_MIN_PROB']:.2%}")] += 1
            rejection_records.append({"i": i, "gate": 9, "side": candidate_side,
                                      "close": close, "stop": stop, "target": target,
                                      "reason": f"bs_prob={jump_adj_prob:.2%} < {cfg['QS_BS_MIN_PROB']:.2%}"})
            continue

        # Gate 10: fee guard
        reached[10] += 1
        fee_ok, fee_reason = fee_guard(close, stop, target,
                                       fee_rate=cfg["QS_FEE_RATE"],
                                       lots=cfg["QS_MIN_LOTS"],
                                       max_fee_share=cfg["QS_MAX_FEE_SHARE"], maker=True)
        if not fee_ok:
            rejected[10] += 1
            reasons[(10, fee_reason)] += 1
            rejection_records.append({"i": i, "gate": 10, "side": candidate_side,
                                      "close": close, "stop": stop, "target": target,
                                      "reason": fee_reason})
            continue

        # Gate 11: liquidation guard
        reached[11] += 1
        liq_ok, liq_reason = liquidation_guard(close, stop,
                                               leverage=cfg["QS_LEVERAGE"],
                                               balance=2.0, lots=cfg["QS_MIN_LOTS"])
        if not liq_ok:
            rejected[11] += 1
            reasons[(11, liq_reason)] += 1
            rejection_records.append({"i": i, "gate": 11, "side": candidate_side,
                                      "close": close, "stop": stop, "target": target,
                                      "reason": liq_reason})
            continue

        # Confidence
        conf = 50
        conf += min(20, abs(deviation_atr) * 8)
        conf += int((jump_adj_prob - 0.5) * 40)
        conf += 10
        conf += int((1.0 - jump_risk / 100.0) * 10)
        conf += 5
        conf = clamp(conf, 0, 95)

        # Gate 12: confidence floor
        reached[12] += 1
        if conf < cfg["QS_MIN_CONFIDENCE"]:
            rejected[12] += 1
            reasons[(12, f"confidence {conf} < {cfg['QS_MIN_CONFIDENCE']}")] += 1
            rejection_records.append({"i": i, "gate": 12, "side": candidate_side,
                                      "close": close, "stop": stop, "target": target,
                                      "confidence": conf,
                                      "reason": f"confidence={conf} < {cfg['QS_MIN_CONFIDENCE']}"})
            continue

        # TRADE ARMED
        last_signal_candle = i
        open_trade = {
            "side": candidate_side,
            "entry": close,
            "stop": stop,
            "target": target,
            "opened_at": i,
            "confidence": conf,
            "deviation_atr": deviation_atr,
            "bs_prob": jump_adj_prob,
            "jump_risk": jump_risk,
        }

    # --- outcomes + counterfactuals ---
    wins = [t for t in trades if t["win"]]
    losses = [t for t in trades if not t["win"]]
    win_rate = (len(wins) / len(trades) * 100) if trades else 0.0
    avg_r_win = (sum(t["R"] for t in wins) / len(wins)) if wins else 0.0
    avg_r_loss = (sum(t["R"] for t in losses) / len(losses)) if losses else 0.0
    total_r = sum(t["R"] for t in trades)

    cf = [r for r in rejection_records if r["side"] is not None]
    cf_wins = cf_losses = cf_unresolved = 0
    cf_by_gate = Counter()
    cf_wins_by_gate = Counter()
    for rec in cf:
        i = rec["i"]
        side = rec["side"]
        close = rec["close"]
        stop = rec["stop"]
        target = rec["target"]
        gate = rec["gate"]
        if stop is None or target is None:
            cf_unresolved += 1
            continue
        risk_dist = abs(close - stop)
        hold_limit = i + cfg["QS_MAX_HOLD_MINUTES"]
        outcome = None
        for j in range(i + 1, min(N, hold_limit + 1)):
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
        if outcome is None:
            px = float(candles[min(hold_limit, N - 1)]["close"])
            r, win = risk_reward(side, close, stop, target, px)
            outcome = "win" if win else "loss"
        if outcome == "win":
            cf_wins += 1
            cf_wins_by_gate[gate] += 1
        else:
            cf_losses += 1
        cf_by_gate[gate] += 1
    cf_total = cf_wins + cf_losses
    cf_win_rate = (cf_wins / cf_total * 100) if cf_total else 0.0

    result = dict(
        cfg=cfg,
        total_candles=N,
        reached={str(g): reached[g] for g in GATE_ORDER},
        rejected={str(g): rejected[g] for g in GATE_ORDER},
        reasons={f"gate{g}|{k}": v for (g, k), v in reasons.items()},
        valid_trades=len(trades),
        wins=len(wins),
        losses=len(losses),
        win_rate=win_rate,
        avg_r_win=avg_r_win,
        avg_r_loss=avg_r_loss,
        total_r=total_r,
        exit_reasons=dict(Counter(t["exit_reason"] for t in trades)),
        trades=trades,
        cf=len(cf), cf_wins=cf_wins, cf_losses=cf_losses,
        cf_unresolved=cf_unresolved, cf_win_rate=cf_win_rate,
        cf_wins_by_gate={str(g): cf_wins_by_gate[g] for g in GATE_ORDER},
        cf_by_gate={str(g): cf_by_gate[g] for g in GATE_ORDER},
    )
    if verbose:
        _print_result(result)
    return result


def _print_result(res):
    print("=" * 72)
    print("XRP QUANTUM SCALPER — GATE MISTAKE ANALYSIS")
    print("=" * 72)
    cfg = res["cfg"]
    print(f"Config : deviation_entry={cfg['QS_DEVIATION_ENTRY']} "
          f"bs_min_prob={cfg['QS_BS_MIN_PROB']} merton_max_risk={cfg['QS_MERTON_MAX_RISK']} "
          f"min_conf={cfg['QS_MIN_CONFIDENCE']} TP_R={cfg['QS_TP_R']} SL_R={cfg['QS_SL_R']}")
    print(f"Total candles processed : {res['total_candles']}")
    print()
    print("--- FUNNEL (entry path) ---")
    prev = res["total_candles"]
    for g in GATE_ORDER:
        r = res["reached"][str(g)]
        rej = res["rejected"][str(g)]
        print(f"Gate {g:2d} {GATE_LABELS[g]:<28} reached={r:5d} rejected={rej:5d} "
              f"reject_rate={rej / r * 100 if r else 0:5.1f}%  of_prev={r / prev * 100 if prev else 0:5.1f}%")
        prev = r - rej
    print(f"{'VALID TRADES':<38} {res['valid_trades']}")
    print()
    print("--- REJECTION REASONS (top) ---")
    items = sorted(res["reasons"].items(), key=lambda kv: -kv[1])[:10]
    for key, cnt in items:
        g = int(key.split("|")[0].replace("gate", ""))
        rsn = key.split("|", 1)[1]
        print(f"  Gate {g} ({GATE_LABELS[g]}): {cnt:5d}x  {rsn}")
    print()
    biggest = max(res["rejected"].items(), key=lambda kv: kv[1])
    print(f"BIGGEST FILTER: Gate {biggest[0]} ({GATE_LABELS[int(biggest[0])]}) — {biggest[1]} rejections")
    print()
    print("--- TRADE OUTCOMES ---")
    print(f"Total valid trades : {res['valid_trades']}")
    print(f"Wins               : {res['wins']}")
    print(f"Losses             : {res['losses']}")
    print(f"Win rate           : {res['win_rate']:.2f}%")
    if res["wins"]:
        print(f"Avg R per win      : {res['avg_r_win']:+.3f}")
    if res["losses"]:
        print(f"Avg R per loss     : {res['avg_r_loss']:+.3f}")
    print(f"Total R            : {res['total_r']:+.3f}")
    print(f"Exit reasons       : {res['exit_reasons']}")
    print()

    def bucket(label, keyfn, buckets, last_inclusive=False):
        print(f"--- WIN RATE BY {label} ---")
        for lo, hi in buckets:
            subset = [t for t in res["trades"] if lo <= keyfn(t) < hi]
            if not subset:
                print(f"  {lo} - {hi}: n=0  (no trades)")
                continue
            w = sum(1 for t in subset if t["win"])
            print(f"  {lo} - {hi}: n={len(subset):3d} wins={w} win_rate={w / len(subset) * 100:5.1f}%  "
                  f"avgR={sum(t['R'] for t in subset) / len(subset):+.3f}")
        if last_inclusive:
            subset = [t for t in res["trades"] if keyfn(t) >= buckets[-1][0]]
            w = sum(1 for t in subset if t["win"])
            print(f"  {buckets[-1][0]}+: n={len(subset):3d} wins={w} "
                  f"win_rate={w / len(subset) * 100 if subset else 0:5.1f}%  "
                  f"avgR={sum(t['R'] for t in subset) / len(subset) if subset else 0:+.3f}")
        print()

    bucket("CONFIDENCE BUCKET", lambda t: t["confidence"], [(80, 85), (85, 90), (90, 96)])
    bucket("DEVIATION BUCKET (|deviation| ATR)", lambda t: abs(t["deviation_atr"]), [(1.5, 2.0), (2.0, 2.5), (2.5, 999)], last_inclusive=True)
    bucket("JUMP RISK BUCKET", lambda t: t["jump_risk"], [(0, 20), (20, 40), (40, 101)], last_inclusive=True)
    bucket("BS PROB BUCKET", lambda t: t["bs_prob"], [(0.60, 0.65), (0.65, 0.70), (0.70, 1.01)], last_inclusive=True)

    print("--- COUNTERFACTUAL: REJECTED ENTRIES (would stop/target have hit first?) ---")
    print(f"Rejected entries with known side (gates 7-12): {res['cf']}")
    print(f"Counterfactual resolved : {res['cf_wins'] + res['cf_losses']} (unresolved={res['cf_unresolved']})")
    print(f"Would-be wins           : {res['cf_wins']}")
    print(f"Would-be losses         : {res['cf_losses']}")
    print(f"Would-be win rate       : {res['cf_win_rate']:.2f}%")
    print("Would-be wins by gate (missed winners if admitted):")
    for g in GATE_ORDER:
        if res["cf_by_gate"][str(g)]:
            print(f"  Gate {g} ({GATE_LABELS[g]}): {res['cf_wins_by_gate'][str(g)]} wins / {res['cf_by_gate'][str(g)]} resolved "
                  f"({res['cf_wins_by_gate'][str(g)] / res['cf_by_gate'][str(g)] * 100 if res['cf_by_gate'][str(g)] else 0:.1f}% would-be win rate)")
    print()


def _check_exit(close, i, candles, trade, kf, atr, cfg):
    side = trade["side"]
    entry = trade["entry"]
    stop = trade["stop"]
    target = trade["target"]
    opened_at = trade["opened_at"]
    # time stop (each candle = 1 minute)
    if i - opened_at > cfg["QS_MAX_HOLD_MINUTES"]:
        return ("time_stop", close)
    if side == "BUY":
        if close <= stop:
            return ("stop", close)
        if close >= target:
            return ("target", close)
        fv2, _ = kf.state()
        atr2 = atr_of([c["close"] for c in candles],
                      [c["high"] for c in candles],
                      [c["low"] for c in candles], 14)
        if atr2 is None or atr2 <= 0:
            atr2 = close * 0.002
        trailing_stop = fv2 - cfg["QS_DEVIATION_EXIT"] * atr2
        if close > entry and trailing_stop > stop:
            trade["stop"] = trailing_stop
    else:
        if close >= stop:
            return ("stop", close)
        if close <= target:
            return ("target", close)
        fv2, _ = kf.state()
        atr2 = atr_of([c["close"] for c in candles],
                      [c["high"] for c in candles],
                      [c["low"] for c in candles], 14)
        if atr2 is None or atr2 <= 0:
            atr2 = close * 0.002
        trailing_stop = fv2 + cfg["QS_DEVIATION_EXIT"] * atr2
        if close < entry and trailing_stop < stop:
            trade["stop"] = trailing_stop
    return None


# --------------------------------------------------------------------------- main
def main():
    with open(CANDLE_PATH) as f:
        candles = json.load(f)
    regimes = compute_regimes(candles)

    sweep = [
        dict(DEFAULTS, QS_BS_MIN_PROB=0.65, QS_DEVIATION_ENTRY=1.5),   # AS-IS (bugs fixed)
        dict(DEFAULTS, QS_BS_MIN_PROB=0.50, QS_DEVIATION_ENTRY=1.5),
        dict(DEFAULTS, QS_BS_MIN_PROB=0.45, QS_DEVIATION_ENTRY=1.5),
        dict(DEFAULTS, QS_BS_MIN_PROB=0.45, QS_DEVIATION_ENTRY=2.0),
        dict(DEFAULTS, QS_BS_MIN_PROB=0.50, QS_DEVIATION_ENTRY=2.0),
    ]
    results = []
    for cfg in sweep:
        print()
        res = run(cfg, candles, regimes, verbose=True)
        results.append(res)

    print("#" * 72)
    print("SWEEP COMPARISON")
    print("#" * 72)
    print(f"{'cfg':<45} {'trades':>6} {'win%':>7} {'avgRwin':>8} {'avgRloss':>8} {'totR':>7} {'cf_win%':>8}")
    for res in results:
        cfg = res["cfg"]
        label = f"dev={cfg['QS_DEVIATION_ENTRY']} bs={cfg['QS_BS_MIN_PROB']} mrisk={cfg['QS_MERTON_MAX_RISK']}"
        print(f"{label:<45} {res['valid_trades']:>6} {res['win_rate']:>6.2f}% "
              f"{res['avg_r_win']:>+7.3f} {res['avg_r_loss']:>+7.3f} {res['total_r']:>+7.3f} {res['cf_win_rate']:>7.2f}%")

    # Write detailed JSON for the as-is (bugs-fixed) and best relaxed config
    best = max(results, key=lambda r: r["win_rate"] if r["valid_trades"] else -1)
    out = {
        "as_is_bugs_fixed": results[0],
        "best_relaxed": best,
        "sweep": [{k: v for k, v in r.items() if k != "trades"} for r in results],
    }
    out_path = os.path.join(ROOT, "tools", "xrp_quantum_gate_analysis.json")
    with open(out_path, "w") as f:
        json.dump(out, f, indent=1)
    print(f"\nDetailed results written to {out_path}")


if __name__ == "__main__":
    main()
