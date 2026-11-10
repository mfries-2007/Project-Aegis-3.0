"""
Full-run indicator series for backtests.

One pass over the whole candle archive builds every indicator as an
array indexed by candle position; the per-candle hot loop then reads
single elements — O(1) per candle instead of re-running every
statistic over the sliding 1500-candle window (which made a run
O(window x archive) even after the numpy swap).

Exactness contract vs the per-window path (numpy_engine.calculate on
the visible window):

- Every trailing statistic (SMA, RSI, ATR, ADX, Bollinger, momentum,
  VWAP) reads exactly the values the per-window path sees, so results
  match to the bit where the reduction order matches and within ~1e-12
  relative otherwise (prefix sums for VWAP).
- EMA/MACD are recursive. The per-window path re-seeds at each window
  start; this engine seeds once at the archive start. While the window
  is still growing (the first LOOKBACK candles) both seeds are candle
  0 and results are identical. After the window saturates, the moved
  seed's weight is (1-alpha)^LOOKBACK ≈ 1e-50 for our spans — far
  below float64 meaning.

Warm-up masks mirror the per-window conditions exactly (which keys are
None below which candle counts), and RSI keeps the pandas 0/0 -> NaN
contract. Verified by tests/test_indicator_numpy_equiv.py and the
decisions-equivalence check run before/after enabling.
"""

import numpy as np
import pandas as pd


def _ema_series(values, span):
    """pandas adjust=False EWM, seeded at the first value. pandas'
    Cython ewm kernel replaces the Python loop (same formula, C
    speed) — identity verified by the equivalence tests."""
    return pd.Series(values).ewm(span=span, adjust=False).mean().to_numpy()


def _macd_series(closes):
    """(line, signal) series — exactly the pandas chain: signal is
    EMA9 of the MACD line seeded at the line's first value."""
    e12 = pd.Series(closes).ewm(span=12, adjust=False).mean().to_numpy()
    e26 = pd.Series(closes).ewm(span=26, adjust=False).mean().to_numpy()
    line = e12 - e26
    sig = pd.Series(line).ewm(span=9, adjust=False).mean().to_numpy()
    return line, sig


def _rolling_mean_series(values, period):
    """Trailing rolling mean (NaN warm-up), element i covers
    values[i-period+1 .. i]."""
    n = values.shape[0]
    out = np.full(n, np.nan)
    if n >= period:
        view = np.lib.stride_tricks.sliding_window_view(values, period)
        out[period - 1 :] = view.mean(axis=1)
    return out


def _rolling_std_series(values, period):
    """Trailing sample std (ddof=1, pandas rolling().std()), NaN
    warm-up."""
    n = values.shape[0]
    out = np.full(n, np.nan)
    if n >= period:
        view = np.lib.stride_tricks.sliding_window_view(values, period)
        out[period - 1 :] = np.std(view, axis=1, ddof=1)
    return out


def _rolling_percentile(values, lookback, min_obs=20):
    """Percentile of each value inside its own trailing history.

    Element i is the fraction of the previous ``lookback`` finite values
    that are <= value[i], i.e. where the current reading sits in its own
    recent distribution. NaN until ``min_obs`` prior values exist, so a
    rank is never reported off too little history.
    """
    n = values.shape[0]
    out = np.full(n, np.nan)
    for i in range(n):
        v = values[i]
        if not np.isfinite(v):
            continue
        prior = values[max(0, i - lookback) : i]
        prior = prior[np.isfinite(prior)]
        if prior.shape[0] < min_obs:
            continue
        out[i] = float(np.count_nonzero(prior <= v)) / float(prior.shape[0])
    return out


def _true_ranges(highs, lows, closes):
    tr = np.empty(highs.shape[0])
    tr[0] = highs[0] - lows[0]
    prev = closes[:-1]
    tr[1:] = np.maximum.reduce(
        (
            highs[1:] - lows[1:],
            np.abs(highs[1:] - prev),
            np.abs(lows[1:] - prev),
        )
    )
    return tr


class SeriesCalculator:
    """Precomputed indicator arrays for one backtest run.

    ``at(i)`` returns the same result dict the per-window engine
    produces for the window ending at candle ``i``.
    """

    def __init__(self, candles, lookback):
        candles = list(candles)
        n = len(candles)
        self.n = n
        self.lookback = max(1, int(lookback))
        if n == 0:
            return

        closes = np.array([float(c["close"]) for c in candles])
        highs = np.array([float(c["high"]) for c in candles])
        lows = np.array([float(c["low"]) for c in candles])
        volumes = np.array(
            [float(c.get("volume", 0.0) or 0.0) for c in candles]
        )
        # Exposed so the per-candle analysis path can hand strategies
        # ZERO-COPY window slices instead of re-extracting float arrays
        # from candle dicts every candle (profiled 2026-10-01:
        # arrays_from_candles/fromiter was 9.7s of a 75s 3k-candle
        # slice — the 1500-window slides by one dict per candle but
        # reconverts ALL of it each time).
        self.closes = closes
        self.highs = highs
        self.lows = lows
        self.volumes = volumes

        # Rolling means / stats: exact trailing windows.
        self.sma20 = _rolling_mean_series(closes, 20)
        self.sma200 = _rolling_mean_series(closes, 200)

        # Recursive series: seeded once at the archive start.
        self.ema20 = _ema_series(closes, 20)
        self.ema50 = _ema_series(closes, 50)
        self.macd_line, self.macd_sig = _macd_series(closes)

        # RSI: simple rolling means of gains/losses over the last 14
        # deltas. Shift deltas by one so index i covers delta(i-14..i).
        deltas = np.diff(closes)
        gains = np.where(deltas > 0, deltas, 0.0)
        losses = np.where(deltas < 0, -deltas, 0.0)
        gains_pad = np.concatenate(([np.nan], gains))
        losses_pad = np.concatenate(([np.nan], losses))
        avg_gain = _rolling_mean_series(gains_pad, 14)
        avg_loss = _rolling_mean_series(losses_pad, 14)
        with np.errstate(invalid="ignore", divide="ignore"):
            rs = avg_gain / avg_loss
            rsi = 100.0 - 100.0 / (1.0 + rs)
        rsi = np.where(
            avg_loss == 0,
            np.where(avg_gain == 0, np.nan, 100.0),
            rsi,
        )
        self.rsi14 = rsi

        # ATR / ADX over global true-range series.
        self.atr14 = _rolling_mean_series(
            _true_ranges(highs, lows, closes), 14
        )
        self.adx14 = self._adx_series(highs, lows, closes)

        # Bollinger (sample std, matching pandas rolling().std()).
        b_mid = _rolling_mean_series(closes, 20)
        b_std = _rolling_std_series(closes, 20)
        self.boll_upper = b_mid + 2.0 * b_std
        self.boll_mid = b_mid
        self.boll_lower = b_mid - 2.0 * b_std

        # Bandwidth percentile (2026-11-03): where the current 4-sigma
        # width sits in its own trailing 200-bar history. The XRP SWING
        # regime gate reads this (filters/xrp_swing/regime.py); without
        # it `regime_ok(None)` admits every regime and the gate is a
        # silent no-op on this precomputed path.
        with np.errstate(invalid="ignore", divide="ignore"):
            bw = 4.0 * b_std / np.where(b_mid == 0, np.nan, np.abs(b_mid))
        self.boll_width_rank = _rolling_percentile(bw, 200, min_obs=20)

        # VWAP over the visible window (grows to `lookback`): prefix
        # sums with an exact window diff.
        tp = (highs + lows + closes) / 3.0
        cum_tp = np.cumsum(tp * volumes)
        cum_v = np.cumsum(volumes)
        idx = np.arange(n)
        w = np.minimum(idx + 1, self.lookback)
        start = idx - w  # -1 while the window is still growing
        prev_tp = np.where(start >= 0, cum_tp[np.maximum(start, 0)], 0.0)
        prev_v = np.where(start >= 0, cum_v[np.maximum(start, 0)], 0.0)
        denom = cum_v - prev_v
        with np.errstate(invalid="ignore", divide="ignore"):
            self.vwap = np.where(denom > 0, (cum_tp - prev_tp) / denom, np.nan)

        self.momentum = np.full(n, np.nan)
        if n > 10:
            # The per-window kernel reads closes[-10] of the (i+1)-
            # length slice = candle i-9 (9-candle difference); mirrored
            # exactly so decisions cannot drift.
            self.momentum[9:] = closes[9:] - closes[:-9]

    @staticmethod
    def _adx_series(highs, lows, closes):
        """ADX(14) series — same chain as the per-window kernel."""
        up = np.diff(highs, prepend=np.nan)
        down = -np.diff(lows, prepend=np.nan)
        plus_dm = np.where(up > 0, up, 0.0)
        minus_dm = np.where(down > 0, down, 0.0)
        tr = _true_ranges(highs, lows, closes)
        atr = _rolling_mean_series(tr, 14)
        with np.errstate(invalid="ignore", divide="ignore"):
            plus_di = 100.0 * _rolling_mean_series(plus_dm, 14) / atr
            minus_di = 100.0 * _rolling_mean_series(minus_dm, 14) / atr
            dx = (
                np.abs(plus_di - minus_di) / (plus_di + minus_di) * 100.0
            )
        return _rolling_mean_series(dx, 14)

    def _finite(self, arr, i, warmup):
        if i < warmup or i >= self.n:
            return None
        value = arr[i]
        if not np.isfinite(value):
            return None
        return float(value)

    def at(self, index):
        """Indicator dict for the window ending at candle `index` —
        same keys and None/NaN contract as numpy_engine.calculate."""
        i = index
        if i < 0 or i >= self.n:
            raise IndexError(f"candle index {i} out of range")

        rsi = None
        if 14 <= i < self.n:
            rsi = float(self.rsi14[i])  # NaN preserved (flat window)

        macd = None
        if 34 <= i < self.n:
            line = float(self.macd_line[i])
            signal = float(self.macd_sig[i])
            # Previous candle's histogram: inside this branch i >= 34,
            # so i - 1 >= 0 and the prior arrays always exist — same
            # value the per-window kernel reads at iloc[-2] (len >= 35
            # there guarantees index -2 is real).
            prev = float(self.macd_line[i - 1] - self.macd_sig[i - 1])
            macd = {
                "macd": line,
                "signal": signal,
                "histogram": float(line - signal),
                "histogram_prev": prev,
            }

        bollinger = None
        if 19 <= i < self.n:
            bollinger = {
                "upper": float(self.boll_upper[i]),
                "middle": float(self.boll_mid[i]),
                "lower": float(self.boll_lower[i]),
                "width_pct_rank": self._finite(self.boll_width_rank, i, 39),
            }

        return {
            "sma20": self._finite(self.sma20, i, 19),
            "sma200": self._finite(self.sma200, i, 199),
            "ema20": self._finite(self.ema20, i, 19),
            "ema50": self._finite(self.ema50, i, 49),
            "rsi14": rsi,
            "macd": macd,
            "atr14": self._finite(self.atr14, i, 13),
            "adx14": self._finite(self.adx14, i, 27),
            "bollinger": bollinger,
            "vwap": self._finite(self.vwap, i, 0),
            "momentum": self._finite(self.momentum, i, 10),
        }
