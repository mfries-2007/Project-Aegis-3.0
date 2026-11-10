"""
Vectorized backtest harness for XRP SCALP strategy (high-selectivity).
Matches parameters in xrp_scalp.py: TP_R=3.0, BS_PROB_THRESHOLD=0.60,
MIN_CONFIDENCE=75, COOLDOWN=10, DEV_PERCENTILE=85.
"""

from __future__ import annotations

import math
import time

import numpy as np

try:
    from numba import njit

    NUMBA_AVAILABLE = True
except ImportError:

    NUMBA_AVAILABLE = False

    def njit(*args, **kwargs):
        def wrap(func):
            return func

        return wrap

from market_data.candle_service import CandleService
from strategy.xrp_scalp.indicators.kalman import kalman_batch
from strategy.xrp_scalp.indicators.black_scholes import bs_batch

# Must match strategy/xrp_scalp/xrp_scalp.py
STOP_ATR_MULT = 0.0
TP_R = 0.5
MIN_STOP_FRACTION = 0.0200
FEE_RATE = 0.00059
MAX_HOLD_CANDLES = 60
COOLDOWN_CANDLES = 30
DEV_LOOKBACK = 300
DEV_PERCENTILE = 90
ORDER_FLOW_MIN = 0.65
VOLATILITY_MIN = 0.0003
VOLATILITY_MAX = 0.010
TREND_STRENGTH_MIN = 0.00015
BS_PROB_THRESHOLD = 0.30
DEV_MULT_RANGING = 1.0
DEV_MULT_TRENDING = 0.5
MIN_CONFIDENCE = 85
LEVERAGE = 25

MAKER_FEE_RATE = FEE_RATE * 0.4
TAKER_FEE_RATE = FEE_RATE


@njit(cache=True)
def _simulate_trades(
    closes, highs, lows, volumes,
    fv, trend, dev,
    bs_prob, bs_vol, bs_drift,
    atr14,
    regimes,
    stop_atr_mult, tp_r, min_stop_frac,
    fee_rate, maker_fee_rate, taker_fee_rate,
    max_hold_candles, cooldown_candles,
    dev_lookback, dev_percentile,
    order_flow_min,
    vol_min, vol_max,
    trend_strength_min,
    bs_prob_threshold,
    dev_mult_ranging, dev_mult_trending,
    starting_balance, lots_start, lots_scaled, balance_threshold,
    leverage,
    min_confidence,
):
    n = closes.shape[0]
    max_trades = n // 2
    t_entry = np.empty(max_trades, dtype=np.float64)
    t_exit = np.empty(max_trades, dtype=np.float64)
    t_side = np.empty(max_trades, dtype=np.int64)
    t_pnl = np.empty(max_trades, dtype=np.float64)
    t_bars = np.empty(max_trades, dtype=np.int64)
    count = 0

    position = 0
    entry_price = 0.0
    stop_price = 0.0
    target_price = 0.0
    entry_candle = 0
    last_signal = -cooldown_candles - 1
    balance = starting_balance

    dev_hist = np.empty(dev_lookback, dtype=np.float64)
    dev_hist_count = 0

    for i in range(300, n):
        c = closes[i]
        if c <= 0:
            continue

        # ---- Exit check ----
        if position != 0:
            hit = False
            exit_px = 0.0
            if position == 1:
                if lows[i] <= stop_price:
                    hit = True
                    exit_px = stop_price
                elif highs[i] >= target_price:
                    hit = True
                    exit_px = target_price
            else:
                if highs[i] >= stop_price:
                    hit = True
                    exit_px = stop_price
                elif lows[i] <= target_price:
                    hit = True
                    exit_px = target_price

            if not hit and (i - entry_candle) >= max_hold_candles:
                hit = True
                exit_px = c

            if hit:
                gross = (exit_px - entry_price) if position == 1 else (entry_price - exit_px)
                entry_fee = entry_price * maker_fee_rate
                exit_fee = exit_px * taker_fee_rate
                net = gross - entry_fee - exit_fee
                balance += net

                t_entry[count] = entry_price
                t_exit[count] = exit_px
                t_side[count] = position
                t_pnl[count] = net
                t_bars[count] = i - entry_candle
                count += 1

                position = 0
                last_signal = i
                continue

        if position != 0:
            continue

        # Cooldown
        if i - last_signal < cooldown_candles:
            continue

        # Vol filter
        atr = atr14[i]
        atr_pct = atr / c if c > 0 else 0.0
        if atr_pct < vol_min or atr_pct > vol_max:
            continue

        # Volume confirmation
        if i >= 10:
            v = volumes[i]
            start = max(0, i - 20)
            vsum = 0.0
            vcnt = 0
            for j in range(start, i):
                vsum += volumes[j]
                vcnt += 1
            vmean = vsum / vcnt if vcnt > 0 else 0.0
            if vmean > 0 and v < vmean:
                continue

        # Kalman
        f = fv[i]
        t = trend[i]
        d = dev[i]

        # Deviation history (circular buffer, numba-compatible)
        if dev_hist_count < dev_lookback:
            dev_hist[dev_hist_count] = d
            dev_hist_count += 1
        else:
            for j in range(dev_lookback - 1):
                dev_hist[j] = dev_hist[j + 1]
            dev_hist[dev_lookback - 1] = d

        if dev_hist_count >= 50:
            tmp = np.empty(dev_hist_count, dtype=np.float64)
            for j in range(dev_hist_count):
                tmp[j] = abs(dev_hist[j])
            # Insertion sort (numba-compatible)
            for j in range(1, dev_hist_count):
                key = tmp[j]
                m = j - 1
                while m >= 0 and tmp[m] > key:
                    tmp[m + 1] = tmp[m]
                    m -= 1
                tmp[m + 1] = key
            k = int(dev_percentile / 100.0 * (dev_hist_count - 1))
            dev_thresh = tmp[min(k, dev_hist_count - 1)]
        else:
            dev_thresh = 0.006
        dev_thresh = max(dev_thresh, 0.006)

        # Regime
        reg = regimes[i]
        is_ranging = reg == 0
        is_trending_bull = reg == 1
        is_trending_bear = reg == 2

        dev_mult = dev_mult_ranging if is_ranging else dev_mult_trending
        eff_dev_thresh = dev_thresh * dev_mult

        # Order flow
        h = highs[i]
        l = lows[i]
        if h <= l:
            ofi = 0.5
        else:
            ofi = (c - l) / (h - l)

        # Signal — trend pullback ONLY, ultra-tight pullback to fair value
        signal_side = 0
        conf = 55

        if (is_trending_bull or is_trending_bear) and abs(t) > trend_strength_min:
            # Price must be extremely close to fair value (ultra-tight pullback)
            if abs(d) <= eff_dev_thresh * 0.6:
                if t > trend_strength_min and ofi > order_flow_min:
                    signal_side = 1
                    conf += 30
                elif t < -trend_strength_min and ofi < (1.0 - order_flow_min):
                    signal_side = -1
                    conf += 30

        if signal_side == 0:
            continue

        # BS prob — confidence modifier only
        p = bs_prob[i]
        bs_edge = p - 0.25
        conf += int(bs_edge * 40)
        conf = min(95, conf + int(p * 20))

        # Vol regime
        if atr_pct < 0.0003:
            conf = min(95, conf + 10)
        elif atr_pct > 0.0006:
            conf = max(50, conf - 10)

        # Regime alignment
        if (is_trending_bull and signal_side == 1) or (is_trending_bear and signal_side == -1):
            conf = min(95, conf + 15)

        # Order flow bonus
        if signal_side == 1 and ofi > order_flow_min:
            conf = min(95, conf + 10)
        elif signal_side == -1 and ofi < (1.0 - order_flow_min):
            conf = min(95, conf + 10)

        if conf < min_confidence:
            continue

        # Stop / target
        stop_dist = max(stop_atr_mult * atr, min_stop_frac * c)
        if signal_side == 1:
            stop_price = c - stop_dist
            target_price = c + tp_r * stop_dist
            entry_price = c
        else:
            stop_price = c + stop_dist
            target_price = c - tp_r * stop_dist
            entry_price = c

        # Fee guard
        entry_fee_amt = entry_price * maker_fee_rate
        exit_fee_amt = entry_price * taker_fee_rate
        total_fee = entry_fee_amt + exit_fee_amt
        risk_amount = stop_dist
        if risk_amount <= 0:
            continue
        fee_share = total_fee / risk_amount
        if fee_share > 0.21:
            continue

        # Liquidation guard
        stop_dist_pct = stop_dist / c
        max_stop_pct = (1.0 / leverage) * 0.8
        if stop_dist_pct > max_stop_pct:
            continue

        position = signal_side
        entry_candle = i
        last_signal = i

    if position != 0:
        exit_px = closes[n - 1]
        gross = (exit_px - entry_price) if position == 1 else (entry_price - exit_px)
        entry_fee = entry_price * maker_fee_rate
        exit_fee = exit_px * taker_fee_rate
        net = gross - entry_fee - exit_fee
        t_entry[count] = entry_price
        t_exit[count] = exit_px
        t_side[count] = position
        t_pnl[count] = net
        t_bars[count] = n - 1 - entry_candle
        count += 1

    return (
        t_entry[:count], t_exit[:count], t_side[:count],
        t_pnl[:count], t_bars[:count],
    )


def run_vectorized_backtest(candles, starting_balance=100.0, lots_start=5,
                            lots_scaled=20, balance_threshold=5.0,
                            leverage=25, symbol="XRPUSD"):
    n = len(candles)
    closes = np.array([float(c['close']) for c in candles], dtype=np.float64)
    highs = np.array([float(c['high']) for c in candles], dtype=np.float64)
    lows = np.array([float(c['low']) for c in candles], dtype=np.float64)
    volumes = np.array(
        [float(c.get('volume', 0.0) or 0.0) for c in candles],
        dtype=np.float64,
    )

    fv, trend, dev = kalman_batch(
        closes, process_noise=3e-5, measurement_noise=0.003)
    probs, _, _, _, bvols, drifts = bs_batch(
        closes, highs, lows,
        lookback=14, tp_r=TP_R, sl_r=1.0)

    atr14 = np.zeros(n, dtype=np.float64)
    tr = np.zeros(n, dtype=np.float64)
    for i in range(1, n):
        dc = closes[i - 1]
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - dc), abs(lows[i] - dc))
    period = 14
    if n > period:
        atr14[period] = tr[1:period + 1].mean()
        for i in range(period + 1, n):
            atr14[i] = (atr14[i - 1] * (period - 1) + tr[i]) / period

    regimes = np.zeros(n, dtype=np.int64)
    for i in range(300, n):
        t = trend[i]
        if t > 0.0002:
            regimes[i] = 1
        elif t < -0.0002:
            regimes[i] = 2

    t0 = time.perf_counter()
    (entries, exits, sides, pnls, bars) = _simulate_trades(
        closes, highs, lows, volumes,
        fv, trend, dev,
        probs, bvols, drifts,
        atr14,
        regimes,
        STOP_ATR_MULT, TP_R, MIN_STOP_FRACTION,
        FEE_RATE, MAKER_FEE_RATE, TAKER_FEE_RATE,
        MAX_HOLD_CANDLES, COOLDOWN_CANDLES,
        DEV_LOOKBACK, DEV_PERCENTILE,
        ORDER_FLOW_MIN,
        VOLATILITY_MIN, VOLATILITY_MAX,
        TREND_STRENGTH_MIN,
        BS_PROB_THRESHOLD,
        DEV_MULT_RANGING, DEV_MULT_TRENDING,
        starting_balance, lots_start, lots_scaled, balance_threshold,
        leverage,
        MIN_CONFIDENCE,
    )
    elapsed = time.perf_counter() - t0

    n_trades = len(pnls)
    if n_trades == 0:
        return {"n_trades": 0, "win_rate": 0.0, "pnl": 0.0,
                "profit_factor": None, "expectancy": 0.0,
                "avg_bars": 0.0, "max_dd": 0.0, "elapsed": elapsed}

    wins = int(np.sum(pnls > 0))
    losses = int(np.sum(pnls < 0))
    win_rate = 100.0 * wins / n_trades
    gross_win = float(np.sum(pnls[pnls > 0]))
    gross_loss = -float(np.sum(pnls[pnls < 0]))
    profit_factor = gross_win / gross_loss if gross_loss > 0 else None
    total_pnl = float(np.sum(pnls))
    expectancy = total_pnl / n_trades
    avg_bars = float(np.mean(bars))

    cum = np.cumsum(pnls)
    running_max = np.maximum.accumulate(cum)
    dd = cum - running_max
    max_dd = float(np.min(dd)) if len(dd) > 0 else 0.0

    return {
        "n_trades": n_trades, "wins": wins, "losses": losses,
        "win_rate": round(win_rate, 2),
        "pnl": round(total_pnl, 4),
        "profit_factor": round(profit_factor, 3) if profit_factor else None,
        "expectancy": round(expectancy, 4),
        "avg_bars": round(avg_bars, 2),
        "max_dd": round(max_dd, 4),
        "elapsed": round(elapsed, 3),
        "gross_win": round(gross_win, 4),
        "gross_loss": round(gross_loss, 4),
    }


def main():
    cs = CandleService()
    candles = cs.load(symbol="XRPUSD", resolution="1m")
    print(f"Loaded {len(candles)} candles")

    cutoff = candles[-1]["time"] - 30 * 24 * 3600
    window = [c for c in candles if c["time"] >= cutoff]
    print(f"30d window: {len(window)} candles")

    result = run_vectorized_backtest(window)
    print("\n=== XRP SCALP Vectorized Backtest (30d, high-selectivity) ===")
    for k, v in result.items():
        print(f"  {k}: {v}")

    print("\n=== Full Archive ===")
    result_full = run_vectorized_backtest(candles)
    for k, v in result_full.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
