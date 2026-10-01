"""
Numpy indicator kernels — fast paths for the per-candle hot loop.

Computes the same statistics as the pandas implementations in
indicators/*.py (identical formulas, verified to 1e-9 by
tests/test_indicator_numpy_equiv.py) without building a DataFrame or
Series per call. Built for the backtest engine, where the analysis
window slides one candle at a time and only the FINAL value of each
indicator is ever read.

2026-10-01: the last pandas ewm Series constructions (EMA/MACD tails)
replaced by direct numpy recursions — pandas' per-call machinery was
~11s of a 75s 3k-candle profile slice (see
backtesting/VECTORISATION.md).
"""

import numpy as np


def arrays_from_candles(candles):
    """(closes, highs, lows, volumes) as float numpy arrays."""
    n = len(candles)
    closes = np.empty(n, dtype=float)
    highs = np.empty(n, dtype=float)
    lows = np.empty(n, dtype=float)
    volumes = np.empty(n, dtype=float)
    for i, candle in enumerate(candles):
        if isinstance(candle, dict):
            closes[i] = candle["close"]
            highs[i] = candle["high"]
            lows[i] = candle["low"]
            volumes[i] = candle.get("volume", 0.0) or 0.0
        else:  # attribute-style candles
            closes[i] = candle.close
            highs[i] = candle.high
            lows[i] = candle.low
            volumes[i] = getattr(candle, "volume", 0.0) or 0.0
    return closes, highs, lows, volumes


def _rolling_mean_last(values, period):
    """Mean of the final `period` values (pandas rolling(period)
    .mean().iloc[-1] equivalent)."""
    if values.shape[0] < period:
        return None
    return float(values[-period:].mean())


def _ema_last(values, span):
    """Last value of the pandas adjust=False EWM mean.

    Numpy recursion (2026-10-01): pandas' Cython ewm computes the same
    adjust=False recursion r = v*alpha + r*(1-alpha), r0 = v0 — but a
    per-call pd.Series + EWM machinery cost ~0.16 ms while the recursion
    over the ≤1500-candle window costs ~10 us. Identity verified by
    tests/test_indicator_numpy_equiv.py (1e-9).
    """
    values = np.asarray(values, dtype=float)
    if values.shape[0] == 0:
        return None
    alpha = 2.0 / (span + 1.0)
    out = np.empty_like(values)
    out[0] = values[0]
    # Scalar carry loop: no pandas objects, no allocation per step.
    prev = out[0]
    for i in range(1, values.shape[0]):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return float(out[-1])


def calculate(candles):
    """Same result dict as IndicatorEngine.calculate (all consumers
    read the same keys), computed on plain arrays."""
    if not candles:
        return {
            key: None
            for key in (
                "sma20", "sma200", "ema20", "ema50", "rsi14", "macd",
                "atr14", "adx14", "bollinger", "vwap", "momentum",
            )
        }
    closes, highs, lows, volumes = arrays_from_candles(candles)
    n = closes.shape[0]

    result = {}

    # Rolling means: only the final window matters.
    result["sma20"] = (
        float(closes[-20:].mean()) if n >= 20 else None
    )
    result["sma200"] = (
        float(closes[-200:].mean()) if n >= 200 else None
    )

    result["ema20"] = _ema_last(closes, 20) if n >= 20 else None
    result["ema50"] = _ema_last(closes, 50) if n >= 50 else None

    result["rsi14"] = _rsi_last(closes, 14)

    result["macd"] = _macd_last(closes) if n >= 35 else None

    result["atr14"] = _atr_last(highs, lows, closes, 14)

    result["adx14"] = _adx_last(highs, lows, closes, 14)

    result["bollinger"] = _bollinger_last(closes, 20)

    if n and volumes.sum() > 0:
        tp = (highs + lows + closes) / 3.0
        result["vwap"] = float((tp * volumes).sum() / volumes.sum())
    else:
        result["vwap"] = None

    result["momentum"] = (
        # pandas: close.iloc[-1] - close.iloc[-period]
        float(closes[-1] - closes[-10]) if n >= 11 else None
    )

    return result


def _rsi_last(closes, period):
    """Exactly the pandas implementation's statistic: simple rolling
    means of gains/losses over the last full window. Flat closes give
    0/0 -> NaN, matching pandas (the engine treats NaN as None)."""
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    if deltas.shape[0] < period:
        return None
    avg_gain = _rolling_mean_last(gains, period)
    avg_loss = _rolling_mean_last(losses, period)
    if avg_loss == 0:
        # pandas 0/0 -> NaN (strategies treat NaN comparisons as False,
        # same behavior as the live engine today)
        return float("nan") if avg_gain == 0 else 100.0
    rs = avg_gain / avg_loss
    return float(100.0 - 100.0 / (1.0 + rs))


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


def _atr_last(highs, lows, closes, period):
    tr = _true_ranges(highs, lows, closes)
    return _rolling_mean_last(tr, period)


def _adx_last(highs, lows, closes, period):
    if highs.shape[0] < period * 2:
        return None
    # pandas diffs keep the leading NaN; our arrays must match that
    # length for the element-wise DI divisions below.
    up = np.diff(highs, prepend=np.nan)
    down = -np.diff(lows, prepend=np.nan)
    plus_dm = np.where(up > 0, up, 0.0)
    minus_dm = np.where(down > 0, down, 0.0)
    tr = _true_ranges(highs, lows, closes)
    atr = _rolling_full(tr, period)
    if atr is None:
        return None
    with np.errstate(invalid="ignore", divide="ignore"):
        plus_di = 100.0 * _rolling_full(plus_dm, period) / atr
        minus_di = 100.0 * _rolling_full(minus_dm, period) / atr
        dx = np.abs(plus_di - minus_di) / (plus_di + minus_di) * 100.0
    return _rolling_mean_last(dx, period)


def _rolling_full(values, period):
    """Full trailing rolling-mean series (NaN warm-up), for
    element-wise combinations."""
    n = values.shape[0]
    out = np.full(n, np.nan)
    if n >= period:
        view = np.lib.stride_tricks.sliding_window_view(values, period)
        out[period - 1 :] = view.mean(axis=1)
    return out


def _bollinger_last(closes, period):
    if closes.shape[0] < period:
        return None
    mean = float(closes[-period:].mean())
    # pandas rolling().std() is sample std (ddof=1)
    std = float(np.std(closes[-period:], ddof=1))
    return {
        "upper": float(mean + 2 * std),
        "middle": float(mean),
        "lower": float(mean - 2 * std),
    }


def bollinger(candles, period=20):
    """Public single-call bollinger for strategies (same dict shape as
    indicators.bollinger.bollinger; verified equivalent)."""
    closes, _, _, _ = arrays_from_candles(candles)
    return _bollinger_last(closes, period)


def _macd_last(closes):
    """MACD exactly as the pandas chain: EMA12 - EMA26 on the close
    series, signal = EMA9 of that line. histogram_prev (previous
    candle's histogram) supports cross-EVENT detection — with only the
    current value, "macd above signal and histogram > 0" is one
    condition written twice (histogram = macd - signal), a persistent
    STATE that fires entries for hours after the actual cross.

    Numpy recursion (2026-10-01) replaces the three pandas ewm Series
    per call (profiled: 7.9s of a 75s 3k-candle slice, ~3.7 ms/candle
    of pandas machinery). Same adjust=False recursion as _ema_last.
    """
    closes = np.asarray(closes, dtype=float)
    n = closes.shape[0]
    if n == 0:
        return {
            "macd": None, "signal": None, "histogram": None,
            "histogram_prev": None,
        }

    def _ewm(values, span):
        alpha = 2.0 / (span + 1.0)
        out = np.empty_like(values)
        out[0] = values[0]
        prev = out[0]
        for i in range(1, values.shape[0]):
            prev = values[i] * alpha + prev * (1.0 - alpha)
            out[i] = prev
        return out

    e12 = _ewm(closes, 12)
    e26 = _ewm(closes, 26)
    line = e12 - e26
    sig = _ewm(line, 9)
    line_f = float(line[-1])
    sig_f = float(sig[-1])
    hist_prev = float(line[-2] - sig[-2]) if n >= 2 else None
    return {
        "macd": line_f,
        "signal": sig_f,
        "histogram": float(line_f - sig_f),
        "histogram_prev": hist_prev,
    }
