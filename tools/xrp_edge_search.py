"""Search for an XRP book with high winrate AND ~5 trades/week AND real edge.

The target is not "81% winrate" on its own -- winrate is nearly free to buy
by shrinking the take-profit, and that is exactly what eats the edge. The
target is a book that clears its own breakeven after costs, at a hit rate
near the 1h book's 81%, at a trade rate near the 15m book's 5.5/week.

Conventions match tools/xrp_micro_lab.py so the numbers are comparable:
signal on bar close, fill at next bar's open, stop-loss checked before
take-profit (conservative), one position at a time, cooldown after exit.

Usage:  python tools/xrp_edge_search.py [timeframe ...]
"""

import sys
import itertools
import math
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pandas as pd

SYMBOL = "XRPUSD"
COST = 0.000525          # maker round trip + spread, per round trip
MAX_HOLD_BARS = 96
COOLDOWN_BARS = 2
MIN_TRADES_PER_WEEK = 3.5   # enough to reach 3-4 trades inside a week


def wilder(series, period):
    return series.ewm(alpha=1.0 / period, adjust=False).mean()


def build_frame(rows):
    frame = pd.DataFrame(rows)
    close, high, low = frame["close"], frame["high"], frame["low"]

    frame["ema20"] = close.ewm(span=20, adjust=False).mean()

    prev_close = close.shift()
    true_range = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    frame["atr14"] = wilder(true_range, 14)
    frame["atr_pct"] = frame["atr14"] / close

    delta = close.diff()
    avg_gain = wilder(delta.clip(lower=0.0), 2)
    avg_loss = wilder((-delta).clip(lower=0.0), 2)
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    frame["rsi2"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

    up_move, down_move = high.diff(), -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    atr = frame["atr14"].replace(0.0, np.nan)
    plus_di = 100.0 * wilder(pd.Series(plus_dm, index=frame.index), 14) / atr
    minus_di = 100.0 * wilder(pd.Series(minus_dm, index=frame.index), 14) / atr
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    frame["adx14"] = wilder(dx.fillna(0.0), 14)

    return frame


def signals(frame, rsi_buy, stretch, max_adx):
    """Boolean long/short entry masks. Vectorised, no lookahead."""
    close = frame["close"].to_numpy()
    ema = frame["ema20"].to_numpy()
    atr = frame["atr14"].to_numpy()
    rsi = frame["rsi2"].to_numpy()
    adx = frame["adx14"].to_numpy()

    with np.errstate(invalid="ignore", divide="ignore"):
        stretch_sd = (close - ema) / atr      # positive = above the mean
    ok = np.isfinite(stretch_sd) & np.isfinite(rsi) & (atr > 0)
    if max_adx is not None:
        ok &= np.isfinite(adx) & (adx <= max_adx)

    long_ = ok & (rsi <= rsi_buy) & (stretch_sd <= -stretch)
    short_ = ok & (rsi >= 100 - rsi_buy) & (stretch_sd >= stretch)
    return long_, short_


def simulate(frame, long_, short_, tp_atr, sl_atr, start, end):
    """Sequential replay over [start, end). Returns per-trade returns."""
    open_px = frame["open"].to_numpy()
    high = frame["high"].to_numpy()
    low = frame["low"].to_numpy()
    close = frame["close"].to_numpy()
    atr = frame["atr14"].to_numpy()

    entries = np.where((long_ | short_)[start:end])[0] + start
    rets, tps, sls = [], [], []
    last_exit = -1

    for i in entries:
        if i <= last_exit + COOLDOWN_BARS or i + 1 >= end:
            continue
        a = atr[i]
        if not np.isfinite(a) or a <= 0:
            continue
        entry = open_px[i + 1]           # fill at the next open
        if not np.isfinite(entry) or entry <= 0:
            continue
        is_long = long_[i]
        tp = entry + (tp_atr * a if is_long else -tp_atr * a)
        sl = entry - (sl_atr * a if is_long else -sl_atr * a)

        exit_px, exit_idx, reason = None, None, None
        limit = min(i + 1 + MAX_HOLD_BARS, end - 1)
        for j in range(i + 1, limit + 1):
            if is_long:
                if low[j] <= sl:
                    exit_px, exit_idx, reason = sl, j, "SL"
                    break
                if high[j] >= tp:
                    exit_px, exit_idx, reason = tp, j, "TP"
                    break
            else:
                if high[j] >= sl:
                    exit_px, exit_idx, reason = sl, j, "SL"
                    break
                if low[j] <= tp:
                    exit_px, exit_idx, reason = tp, j, "TP"
                    break
        if exit_px is None:
            exit_px, exit_idx, reason = close[limit], limit, "TIME"

        direction = 1.0 if is_long else -1.0
        gross = direction * (exit_px - entry) / entry
        rets.append(gross - COST)
        tps.append(abs(tp - entry) / entry)
        sls.append(abs(sl - entry) / entry)
        last_exit = exit_idx

    return np.array(rets), np.array(tps), np.array(sls)


def stats(rets, tps, sls, span_days):
    if len(rets) == 0:
        return None
    wins = rets > 0
    wr = wins.mean()
    tp_pct = float(np.median(tps))
    sl_pct = float(np.median(sls))
    breakeven = (sl_pct + COST) / (tp_pct + sl_pct)
    gross_win = float(np.mean(tps))
    net_ev = float(rets.mean())
    return dict(
        n=len(rets), wr=wr, tp=tp_pct, sl=sl_pct, be=breakeven,
        ev=net_ev, per_week=len(rets) / span_days * 7.0,
        fee_share=(COST / gross_win) if gross_win else 1.0,
    )


def week_double(wr, tp, sl, per_week, leverage):
    """P(reaching 2x inside 7 days) for a book at a given leverage."""
    win = leverage * (tp - COST)
    loss = leverage * (sl + COST)
    if win <= 0 or loss >= 1.0:
        return 0.0, None
    k = 0
    growth = 1.0
    while growth < 2.0 and k < 40:
        growth *= (1.0 + win)
        k += 1
    if growth < 2.0:
        return 0.0, k
    p_seq = wr ** k
    # probability of seeing at least k trades inside a week
    lam = per_week
    arrival = 0.0
    term = math.exp(-lam)
    for i in range(k):
        if i > 0:
            term *= lam / i
        arrival += term
    return p_seq * (1.0 - arrival) if arrival < 1 else 0.0, k


def main():
    timeframes = sys.argv[1:] or ["15m", "5m"]
    from market_data.candle_service import CandleService

    grid = list(itertools.product(
        (2, 5, 10),          # rsi_buy  (rsi_sell = 100 - x)
        (0.6, 0.8, 1.0, 1.2),  # stretch in ATR
        (1.0, 1.5, 2.0),     # tp_atr
        (2.0, 3.0, 4.0),     # sl_atr
        (None, 28),          # max_adx
    ))

    for tf in timeframes:
        rows = CandleService().load(SYMBOL, tf)
        if not rows:
            print(f"{tf}: no candles")
            continue
        frame = build_frame(rows)
        span_days = (frame["time"].iloc[-1] - frame["time"].iloc[0]) / 86400.0
        cut = int(len(frame) * 0.6)
        is_days = (frame["time"].iloc[cut - 1] - frame["time"].iloc[0]) / 86400.0
        oos_days = span_days - is_days

        print(f"\n===== {tf}: {len(frame)} bars, {span_days:.0f} days "
              f"(in-sample {is_days:.0f}d / held-out {oos_days:.0f}d) =====")

        results = []
        for rsi_buy, stretch, tp_atr, sl_atr, max_adx in grid:
            if tp_atr >= sl_atr:      # keep the 1:N shape of the real books
                continue
            long_, short_ = signals(frame, rsi_buy, stretch, max_adx)
            rets, tps, sls = simulate(frame, long_, short_, tp_atr, sl_atr, 60, cut)
            s = stats(rets, tps, sls, is_days)
            if s is None or s["n"] < 40:
                continue
            if s["per_week"] < MIN_TRADES_PER_WEEK:
                continue
            s.update(dict(rsi=rsi_buy, stretch=stretch, tp_atr=tp_atr,
                          sl_atr=sl_atr, adx=max_adx, params=(rsi_buy, stretch, tp_atr, sl_atr, max_adx)))
            results.append(s)

        print(f"  {len(results)} configurations pass frequency + sample floor")
        if not results:
            continue

        results.sort(key=lambda r: -r["ev"])
        print(f"\n  TOP 10 BY IN-SAMPLE NET EV (per trade, after {COST*100:.3f}% cost)")
        print(f"  {'rsi':>3} {'strch':>5} {'tp/sl':>9} {'adx':>4} | "
              f"{'n':>4} {'wr':>6} {'brk':>6} {'net':>8} {'tr/wk':>6} | "
              f"{'OOS n':>5} {'OOS wr':>6} {'OOS net':>8} {'verdict':>10}")
        print("  " + "-" * 96)
        for r in results[:10]:
            long_, short_ = signals(frame, r["rsi"], r["stretch"], r["adx"])
            o_rets, o_tps, o_sls = simulate(frame, long_, short_, r["tp_atr"], r["sl_atr"], cut, len(frame))
            o = stats(o_rets, o_tps, o_sls, oos_days)
            if o is None:
                oos_txt = f"{'-':>5} {'-':>6} {'-':>8} {'no trades':>10}"
            else:
                verdict = "HOLDS" if o["ev"] > 0 else "fails"
                oos_txt = f"{o['n']:>5} {o['wr']:>6.1%} {100*o['ev']:>7.4f}% {verdict:>10}"
            print(f"  {r['rsi']:>3} {r['stretch']:>5.1f} {r['tp_atr']:>4.1f}/{r['sl_atr']:<4.1f} "
                  f"{str(r['adx']):>4} | {r['n']:>4} {r['wr']:>6.1%} {r['be']:>6.1%} "
                  f"{100*r['ev']:>7.4f}% {r['per_week']:>6.1f} | {oos_txt}")

        # Best in-sample config that also clears breakeven, checked OOS.
        for r in results:
            if r["wr"] < r["be"]:
                continue
            long_, short_ = signals(frame, r["rsi"], r["stretch"], r["adx"])
            o_rets, o_tps, o_sls = simulate(frame, long_, short_, r["tp_atr"], r["sl_atr"], cut, len(frame))
            o = stats(o_rets, o_tps, o_sls, oos_days)
            if o is None or o["ev"] <= 0:
                continue
            print(f"\n  SURVIVOR on {tf}: rsi{r['rsi']} stretch{r['stretch']} "
                  f"tp{r['tp_atr']}/sl{r['sl_atr']} adx{r['adx']}")
            print(f"    in-sample : {r['n']} trades, {r['wr']:.1%} wr vs {r['be']:.1%} breakeven, "
                  f"{100*r['ev']:+.4f}%/trade, {r['per_week']:.1f}/wk")
            print(f"    held-out  : {o['n']} trades, {o['wr']:.1%} wr vs {o['be']:.1%} breakeven, "
                  f"{100*o['ev']:+.4f}%/trade")
            for lev in (5.0, 10.0, 25.0):
                p, k = week_double(o["wr"], o["tp"], o["sl"], o["per_week"], lev)
                print(f"      at {lev:>4.0f}x: {'needs ' + str(k) + ' wins' if k else 'cannot double':<18} "
                      f"P(double in 7d) = {p:.2%}")
            break
        else:
            print(f"\n  NO configuration on {tf} cleared breakeven in-sample and held it out-of-sample.")


if __name__ == "__main__":
    main()
