"""XRP MICRO lab -- measure the micro book on the real archive (2026-11-04).

The lab exists because a strategy that has not been replayed through the
archive is a hypothesis, not a book. It does three things and refuses to
do a fourth:

1. Computes its own indicators (EMA/ATR/RSI(2)/ADX/percentile rank) from
   the 1m and 5m candles in the store -- no dependency on the decision
   engines, so the measurement cannot inherit their bugs.
2. Feeds each candidate bar to the REAL ``XRPMicroReversion.evaluate()``
   that the live engine calls, and takes the geometry it returns. If the
   lab and the strategy ever disagree, the strategy wins.
3. Replays fills bar by bar: entry at the NEXT bar's open, stop checked
   before target on the same bar (the conservative direction), time stop
   at the close. Costs are charged on notional every round trip.

What it refuses to do: pick parameters by looking at the answer. The
sweep is printed in full, including the combinations that lose, and the
selection rule is stated up front (highest net edge per trade with at
least 100 trades).

Usage:
    python tools/xrp_micro_lab.py                 # sweep, both timeframes
    python tools/xrp_micro_lab.py 5m              # one timeframe
"""

import os
import random
import statistics
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from filters.xrp_micro import knobs  # noqa: E402
from filters.xrp_micro.admission import (  # noqa: E402
    COST_PER_ROUND_TRIP,
    LOT_SIZE,
    min_target_pct,
)
from market_data.candle_service import CandleService  # noqa: E402
from strategy.xrp_micro.micro_reversion import XRPMicroReversion  # noqa: E402

SYMBOL = "XRPUSD"
MAX_HOLD_BARS = 120
MIN_TRADES_FOR_VERDICT = 100

# (tp_atr, sl_atr) -- the ratio is what sets the random-walk baseline,
# the multiple is what sets the absolute size against a fixed cost.
COMBOS = (
    (1.0, 3.0),
    (1.0, 2.0),
    (1.0, 4.0),
    (2.0, 6.0),
    (3.0, 9.0),
)


# ----------------------------------------------------------------------
# INDICATORS (from scratch)
# ----------------------------------------------------------------------


def wilder(series, period):
    return series.ewm(alpha=1.0 / period, adjust=False).mean()


def build_frame(rows):
    """Candles + every indicator the strategy reads, in one frame."""

    frame = pd.DataFrame(rows)
    close = frame["close"]
    high = frame["high"]
    low = frame["low"]

    frame["ema20"] = close.ewm(span=20, adjust=False).mean()

    prev_close = close.shift()
    true_range = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    frame["atr14"] = wilder(true_range, 14)
    frame["atr_pct"] = frame["atr14"] / close

    # RSI(2): Wilder smoothing on a 2-period average -- the shortest
    # exhaustion read that still has a definition.
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = wilder(gain, 2)
    avg_loss = wilder(loss, 2)
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    frame["rsi2"] = 100.0 - (100.0 / (1.0 + rs))
    frame["rsi2"] = frame["rsi2"].fillna(50.0)

    # ADX(14): directional movement, smoothed.
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    atr = frame["atr14"].replace(0.0, np.nan)
    plus_di = 100.0 * wilder(pd.Series(plus_dm, index=frame.index), 14) / atr
    minus_di = 100.0 * wilder(pd.Series(minus_dm, index=frame.index), 14) / atr
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    frame["adx14"] = wilder(dx.fillna(0.0), 14)

    # Trailing percentile of volatility -- the regime gate's input.
    frame["atr_pct_rank"] = (
        frame["atr_pct"].rolling(2016, min_periods=200).rank(pct=True)
    )

    frame["low_10"] = low.rolling(10, min_periods=1).min()
    frame["high_10"] = high.rolling(10, min_periods=1).max()

    return frame


# ----------------------------------------------------------------------
# REPLAY
# ----------------------------------------------------------------------


def replay(frame, tp_atr, sl_atr, max_hold=MAX_HOLD_BARS):
    """Walk the archive through the real strategy. Returns trade records."""

    os.environ[knobs.TP_ATR_ENV] = str(tp_atr)
    os.environ[knobs.SL_ATR_ENV] = str(sl_atr)

    strategy = XRPMicroReversion()

    high = frame["high"].to_numpy()
    low = frame["low"].to_numpy()
    open_px = frame["open"].to_numpy()
    close = frame["close"].to_numpy()
    times = frame["time"].to_numpy()
    ema = frame["ema20"].to_numpy()
    atr = frame["atr14"].to_numpy()
    rsi = frame["rsi2"].to_numpy()
    adx = frame["adx14"].to_numpy()
    atr_pct_arr = frame["atr_pct"].to_numpy()
    rank = frame["atr_pct_rank"].to_numpy()
    low_10 = frame["low_10"].to_numpy()
    high_10 = frame["high_10"].to_numpy()

    min_stretch = strategy.MIN_STRETCH_ATR

    n = len(frame)
    trades = []
    next_allowed = 0
    last_exit = None

    for i in range(60, n - max_hold - 2):
        if i < next_allowed:
            continue

        a = atr[i]
        if not np.isfinite(a) or a <= 0 or not np.isfinite(ema[i]):
            continue

        stretch = (close[i] - ema[i]) / a
        if abs(stretch) < min_stretch * 0.9:  # cheap superset prefilter
            continue

        analysis = {
            "symbol": SYMBOL,
            "trade_mode": "MICRO",
            "price": float(close[i]),
            "time": int(times[i]),
            "bars_since_exit": (i - last_exit) if last_exit is not None else 999,
            "balance": 1000.0,  # sizing-neutral: geometry is what we measure
            "indicators": {
                "ema20": float(ema[i]),
                "atr14": float(a),
                "rsi2": float(rsi[i]),
                "adx14": float(adx[i]) if np.isfinite(adx[i]) else None,
                "atr_pct": float(atr_pct_arr[i]),
                "atr_pct_rank": float(rank[i]) if np.isfinite(rank[i]) else None,
                "low_10": float(low_10[i]),
                "high_10": float(high_10[i]),
            },
        }

        result = strategy.evaluate(analysis)
        if not result.get("valid"):
            continue

        side = result["side"]
        entry = float(open_px[i + 1])
        tp = float(result["structural_tp"])
        sl = float(result["structural_sl"])

        # Re-anchor the geometry on the actual fill.
        tp_pct = abs(tp - close[i]) / close[i]
        sl_pct = abs(sl - close[i]) / close[i]
        if side == "BUY":
            tp = entry * (1.0 + tp_pct)
            sl = entry * (1.0 - sl_pct)
        else:
            tp = entry * (1.0 - tp_pct)
            sl = entry * (1.0 + sl_pct)

        exit_price = None
        exit_reason = None
        bars_held = 0

        for j in range(i + 1, min(i + 1 + max_hold, n)):
            bars_held = j - i
            hi = high[j]
            lo = low[j]
            if side == "BUY":
                if lo <= sl:  # stop first: conservative
                    exit_price, exit_reason = sl, "stop"
                    break
                if hi >= tp:
                    exit_price, exit_reason = tp, "target"
                    break
            else:
                if hi >= sl:
                    exit_price, exit_reason = sl, "stop"
                    break
                if lo <= tp:
                    exit_price, exit_reason = tp, "target"
                    break
        if exit_price is None:
            exit_price = float(close[min(i + 1 + max_hold, n) - 1])
            exit_reason = "time"

        direction = 1.0 if side == "BUY" else -1.0
        gross = direction * (exit_price - entry) / entry

        trades.append(
            {
                "ts": int(times[i]),
                "side": side,
                "entry": entry,
                "exit_price": float(exit_price),
                "reason": exit_reason,
                "bars": bars_held,
                "gross": gross,
                "net": gross - COST_PER_ROUND_TRIP,
                "tp_pct": tp_pct,
                "sl_pct": sl_pct,
                "stretch": float(stretch),
                "hour": int((int(times[i]) // 3600) % 24),
            }
        )

        last_exit = i + 1 + bars_held
        next_allowed = last_exit + int(strategy.COOLDOWN_BARS)

    return trades


# ----------------------------------------------------------------------
# STATS
# ----------------------------------------------------------------------


def summarise(trades, span_days):
    if not trades:
        return None

    wins = [t for t in trades if t["net"] > 0]
    gross_wins = [t for t in trades if t["gross"] > 0]
    losses = [t for t in trades if t["gross"] <= 0]

    avg_tp = statistics.mean(t["tp_pct"] for t in trades)
    avg_sl = statistics.mean(t["sl_pct"] for t in trades)
    baseline = avg_sl / (avg_tp + avg_sl)  # random-walk hit rate

    net_edges = [t["net"] for t in trades]
    years = max(span_days / 365.0, 1e-9)

    return {
        "n": len(trades),
        "wr": len(gross_wins) / len(trades),
        "wr_net": len(wins) / len(trades),
        "avg_tp": avg_tp,
        "avg_sl": avg_sl,
        "baseline_wr": baseline,
        "edge_over_random": len(gross_wins) / len(trades) - baseline,
        "breakeven_wr": (avg_sl + COST_PER_ROUND_TRIP) / (avg_sl + avg_tp),
        "mean_net": statistics.mean(net_edges),
        "median_net": statistics.median(net_edges),
        "per_year": len(trades) / years,
        "hold_median": statistics.median(t["bars"] for t in trades),
        "time_stop_share": sum(1 for t in trades if t["reason"] == "time") / len(trades),
    }


def week_double(wr, tp_pct, sl_pct, per_week, leverage, trials=8000, seed=11):
    """P(double in a week) / P(wiped) at a given leverage, from measured
    winrate and measured geometry. Same arithmetic as xrp_week_double."""

    rng = random.Random(seed)
    win_move = leverage * (tp_pct - COST_PER_ROUND_TRIP)
    loss_move = leverage * (sl_pct + COST_PER_ROUND_TRIP)

    if win_move <= 0:
        return 0.0, 0.0, 1.0  # no win can pay the cost: certain bleed

    hits = ruins = 0
    finals = []
    for _ in range(trials):
        balance = 1.0
        for _ in range(max(1, int(per_week))):
            if rng.random() < wr:
                balance *= 1.0 + win_move
            else:
                balance *= 1.0 - loss_move
            if balance <= 0.0:
                break
        finals.append(balance)
        ruins += 1 if balance <= 0.0 else 0
        hits += 1 if balance >= 2.0 else 0
    return hits / trials, ruins / trials, statistics.median(finals)


def quick(trades):
    """(n, winrate, mean net edge) for a trade subset."""

    if not trades:
        return 0, 0.0, 0.0
    wins = sum(1 for t in trades if t["gross"] > 0)
    return (
        len(trades),
        wins / len(trades),
        statistics.mean(t["net"] for t in trades),
    )


def tune(timeframe="5m", split=0.6):
    """Selectivity sweep with a held-out split.

    The archive is cut in time, not at random: the earlier 60% selects
    the configuration, the later 40% judges it. A rule picked on the same
    trades it is scored on is a description of the past, not a filter.
    """

    rows = CandleService().load(SYMBOL, timeframe)
    frame = build_frame(rows)
    span_days = (frame["time"].iloc[-1] - frame["time"].iloc[0]) / 86400.0
    first = int(frame["time"].iloc[0])
    last = int(frame["time"].iloc[-1])
    cut = int(first + (last - first) * split)

    print(
        f"==== SELECTIVITY SWEEP: {timeframe}, {span_days:.0f} days "
        f"({split:.0%} in-sample / {1 - split:.0%} held out) ===="
    )
    print(
        f"in-sample ends {pd.to_datetime(cut, unit='s')}  "
        f"cost/trade {100 * COST_PER_ROUND_TRIP:.4f}%\n"
    )

    grid = [
        (stretch, rsi, regime)
        for stretch in (1.2, 1.6, 2.0)
        for rsi in (10.0, 5.0)
        for regime in ("expanded", "all")
    ]

    header = (
        f"{'tp/sl':>8}{'stretch':>9}{'rsi':>6}{'regimes':>10}"
        f"{'n in':>7}{'wr in':>8}{'net in':>10}"
        f"{'n out':>7}{'wr out':>8}{'net out':>10}"
    )

    rows_out = []
    for tp_atr, sl_atr in ((1.0, 2.0), (1.0, 3.0)):
        print(header)
        print("-" * len(header))
        for stretch, rsi, regime in grid:
            os.environ[knobs.STRETCH_ENV] = str(stretch)
            os.environ[knobs.RSI_BUY_ENV] = str(rsi)
            os.environ[knobs.RSI_SELL_ENV] = str(100.0 - rsi)
            os.environ[knobs.REGIMES_ENV] = regime
            trades = replay(frame, tp_atr, sl_atr)
            ins = [t for t in trades if t["ts"] < cut]
            oos = [t for t in trades if t["ts"] >= cut]
            n_in, wr_in, net_in = quick(ins)
            n_out, wr_out, net_out = quick(oos)
            print(
                f"{f'{tp_atr}/{sl_atr}':>8}{stretch:>9.1f}{rsi:>6.0f}{regime:>10}"
                f"{n_in:>7}{100 * wr_in:>7.1f}%{100 * net_in:>9.4f}%"
                f"{n_out:>7}{100 * wr_out:>7.1f}%{100 * net_out:>9.4f}%"
            )
            if n_in >= 40 and n_out >= 25:
                rows_out.append(
                    (net_in, net_out, tp_atr, sl_atr, stretch, rsi, regime,
                     n_in, wr_in, n_out, wr_out)
                )
        print()

    for name in (knobs.STRETCH_ENV, knobs.RSI_BUY_ENV, knobs.RSI_SELL_ENV,
                 knobs.REGIMES_ENV):
        os.environ.pop(name, None)

    if not rows_out:
        print("VERDICT: no configuration produced enough trades to judge.")
        return

    rows_out.sort(key=lambda row: row[0], reverse=True)
    best = rows_out[0]
    net_in, net_out, tp_atr, sl_atr, stretch, rsi, regime, n_in, wr_in, n_out, wr_out = best

    print("==== BEST IN-SAMPLE, JUDGED OUT-OF-SAMPLE ====")
    print(
        f"{timeframe} tp/sl {tp_atr}/{sl_atr} ATR  stretch {stretch} ATR  "
        f"rsi {rsi:.0f}/{100 - rsi:.0f}  regimes {regime}"
    )
    print(f"in-sample  : {n_in} trades, wr {100 * wr_in:.1f}%, net {100 * net_in:+.4f}%/trade")
    print(f"held out   : {n_out} trades, wr {100 * wr_out:.1f}%, net {100 * net_out:+.4f}%/trade")
    if net_in > 0 and net_out > 0:
        print(
            "VERDICT: positive in both halves -- the edge survived the "
            "held-out window and the book is worth carrying."
        )
    elif net_out > 0:
        print(
            "VERDICT: positive held out but not in sample -- the selection "
            "is not stable; do not ship."
        )
    else:
        print(
            "VERDICT: the held-out window is negative. Whatever the "
            "in-sample number said, this book does not pay its fees."
        )


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "tune":
        tune(sys.argv[2] if len(sys.argv) > 2 else "5m")
        return

    wanted = sys.argv[1] if len(sys.argv) > 1 else None
    timeframes = [wanted] if wanted else ["5m", "1m"]

    print("==== XRP MICRO LAB -- from-scratch book on the real archive ====")
    print(f"symbol {SYMBOL}  mode MICRO  cost/trade {100 * COST_PER_ROUND_TRIP:.4f}%")
    print(f"target floor (4x cost): {100 * min_target_pct():.3f}%\n")

    best = None

    for timeframe in timeframes:
        rows = CandleService().load(SYMBOL, timeframe)
        frame = build_frame(rows)
        span_days = (frame["time"].iloc[-1] - frame["time"].iloc[0]) / 86400.0

        print(
            f"--- {timeframe}: {len(frame)} bars, {span_days:.0f} days, "
            f"ATR% median {100 * frame['atr_pct'].median():.3f}% ---"
        )
        header = (
            f"{'tp/sl ATR':>12}{'trades':>8}{'per yr':>8}{'wr':>8}{'base':>7}"
            f"{'edge':>7}{'be':>7}{'net/trade':>11}{'hold':>7}{'time%':>7}"
        )
        print(header)
        print("-" * len(header))

        for tp_atr, sl_atr in COMBOS:
            trades = replay(frame, tp_atr, sl_atr)
            stats = summarise(trades, span_days)
            if stats is None:
                print(f"{f'{tp_atr}/{sl_atr}':>12}{'0':>8}   no fills")
                continue
            print(
                f"{f'{tp_atr}/{sl_atr}':>12}{stats['n']:>8}"
                f"{stats['per_year']:>8.0f}{100 * stats['wr']:>7.1f}%"
                f"{100 * stats['baseline_wr']:>6.1f}%"
                f"{100 * stats['edge_over_random']:>6.1f}%"
                f"{100 * stats['breakeven_wr']:>6.1f}%"
                f"{100 * stats['mean_net']:>10.4f}%"
                f"{stats['hold_median']:>7.0f}"
                f"{100 * stats['time_stop_share']:>6.0f}%"
            )
            if (
                stats["n"] >= MIN_TRADES_FOR_VERDICT
                and stats["mean_net"] > 0
                and (best is None or stats["mean_net"] > best[0])
            ):
                best = (stats["mean_net"], timeframe, tp_atr, sl_atr, stats, trades)
        print()

    if best is None:
        print("VERDICT: no combination cleared 100 trades at a positive net edge.")
        print("The micro book does not pay its fees at these geometries.")
        return

    net_edge, timeframe, tp_atr, sl_atr, stats, trades = best

    print("==== WINNER BY THE STATED RULE (net edge, >=100 trades) ====")
    print(f"{timeframe} tp/sl {tp_atr}/{sl_atr} ATR")
    print(f"trades            : {stats['n']} ({stats['per_year']:.0f}/yr)")
    print(
        f"winrate           : {100 * stats['wr']:.2f}% "
        f"(random-walk baseline {100 * stats['baseline_wr']:.2f}%)"
    )
    print(f"edge over random  : {100 * stats['edge_over_random']:+.2f} pp")
    print(f"breakeven winrate : {100 * stats['breakeven_wr']:.2f}%")
    print(f"net edge / trade  : {100 * stats['mean_net']:+.4f}% of notional")
    print(
        f"median hold       : {stats['hold_median']:.0f} bars "
        f"(time stops {100 * stats['time_stop_share']:.0f}%)"
    )

    print()
    print("--- HOUR-OF-DAY SPLIT (justifies the session filter or not) ---")
    by_hour = {}
    for trade in trades:
        by_hour.setdefault(trade["hour"], []).append(trade["net"])
    print(f"{'hour':>5}{'trades':>8}{'wr':>8}{'net/trade':>12}")
    for hour in sorted(by_hour):
        bucket = by_hour[hour]
        wins = sum(1 for value in bucket if value > 0)
        print(
            f"{hour:>5}{len(bucket):>8}{100 * wins / len(bucket):>7.0f}%"
            f"{100 * statistics.mean(bucket):>11.4f}%"
        )

    print()
    print("--- CAN THIS BOOK DOUBLE $1 IN A WEEK? ---")
    per_week = stats["per_year"] / 52.0
    print(
        f"measured rate: {per_week:.1f} trades/week, "
        f"wr {100 * stats['wr']:.1f}%, "
        f"tp {100 * stats['avg_tp']:.3f}% / sl {100 * stats['avg_sl']:.3f}%"
    )
    print(f"{'leverage':>10}{'reached $2':>12}{'wiped':>9}{'median':>9}")
    for leverage in (5, 10, 20, 40, 60, 80):
        hit, ruin, median_final = week_double(
            stats["wr"], stats["avg_tp"], stats["avg_sl"], per_week, leverage
        )
        print(
            f"{leverage:>9}x{100 * hit:>11.1f}%{100 * ruin:>8.1f}%"
            f"{median_final:>9.3f}"
        )

    print()
    print("--- WEEKS TO DOUBLE AT A SIZE THAT SURVIVES TWO LOSSES ---")
    for leverage in (2, 5, 10):
        loss_move = leverage * (stats["avg_sl"] + COST_PER_ROUND_TRIP)
        win_move = leverage * (stats["avg_tp"] - COST_PER_ROUND_TRIP)
        if win_move <= 0:
            continue
        # Expectation per trade, not all-win: this is the honest number.
        expected = stats["wr"] * np.log1p(win_move) + (1 - stats["wr"]) * np.log1p(
            -loss_move
        )
        if expected <= 0:
            print(
                f"  {leverage:>2}x (one loss -{100 * loss_move:.1f}%): "
                "negative expectation -- never doubles"
            )
            continue
        weeks = np.log(2.0) / (expected * per_week)
        print(
            f"  {leverage:>2}x (one loss -{100 * loss_move:.1f}%): "
            f"{weeks:.1f} weeks to double in expectation"
        )


if __name__ == "__main__":
    main()
