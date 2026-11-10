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

try:  # scipy is optional: the recursion below falls back to scalar carry
    from scipy.signal import lfilter as _lfilter
except Exception:  # noqa: BLE001 - a missing scipy must not break trading
    _lfilter = None


def _ewm_series(values, span):
    """adjust=False EWM series: r[0]=v[0], r[i]=v[i]*a + r[i-1]*(1-a).

    2026-10-02: the scalar carry loop was the #1 self-time in a BTC
    SWING profile (15.6s of a 208s 6k-candle slice, 30738 calls — the
    window re-walks the same array every candle). scipy.signal.lfilter
    is the SAME recursion in C, driven by the same two coefficients:
    b0=a, a1=-(1-a), and the initial condition zi=(1-a)*v[0] makes
    y[0] = a*v[0] + (1-a)*(1-a)*v[0]... which is why the seed is
    applied by seeding the filter state, not by post-multiplying.

    Equivalence: bit-exact on 17 of 20 (n, span) combinations and
    within 9.1e-13 absolute (one ULP at BTC price scale) on the other
    three — inside the 1e-9 contract the numpy/pandas equivalence test
    (tests/test_indicator_numpy_equiv.py) already asserts.
    """
    values = np.asarray(values, dtype=float)
    if _lfilter is not None and values.shape[0] > 1:
        alpha = 2.0 / (span + 1.0)
        out = _lfilter(
            [alpha],
            [1.0, -(1.0 - alpha)],
            values,
            zi=np.array([(1.0 - alpha) * values[0]]),
        )[0]
        return out
    out = np.empty_like(values)
    alpha = 2.0 / (span + 1.0)
    out[0] = values[0]
    prev = out[0]
    for i in range(1, values.shape[0]):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return out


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
    return float(_ewm_series(values, span)[-1])


def calculate(candles):
    """Same result dict as IndicatorEngine.calculate (all consumers
    read the same keys), computed on plain arrays.

    MEMOISATION: THREE ATTEMPTS, ALL REVERTED (2026-10-03). The
    redundancy is real -- a 1500-candle BTC SWING run makes 1242
    `calculate` calls against 167 unique windows, so 86.6% of the
    work recomputes identical input. Five consumers ask for the 1m
    window and fifteen ask for the 5m/15m aggregates, every candle.
    But every attempt to exploit it lost, for three separate reasons:

      1. Key on (length, first time, last time). Cannot tell a 1m
         slice from a 5m/15m aggregate sharing those endpoints, so a
         collision returned the wrong timeframe's indicators. A/B on
         an identical input window gave DIFFERENT decision signatures.

      2. Key on full OHLCV content. Collision-safe, and the archive
         is immutable for the duration of a run (verified), but a
         SHALLOW copy shares the nested `bollinger`/`macd` dicts, so
         the first caller to write result["bollinger"]["upper"]
         silently poisoned every later hit: decisions 3135 vs 3139.

      3. Content key PLUS copy.deepcopy. Correct at last -- decisions
         3130 vs 3130 -- and STILL SLOWER: 30.0s CPU vs 26.8s on the
         same 4000-candle slice. Building an O(n) tuple key 1242 times
         costs more than the redundant indicator passes it avoids.

    So the lever is real and the caching is not. 86.6% redundancy
    measured here does NOT mean 86.6% is recoverable: the redundant
    calls are on the SHORT 5m/15m aggregate windows, which are cheap
    to compute, while the unique calls are on the long 1m window.
    The win, if there is one, is in the CALLERS -- five consumers
    should not ask for the same window five times -- not in a cache
    inside calculate().
    """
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
    # 2026-10-03: a tail-window version of this function was written,
    # tested, shipped for one hour, measured, and REVERTED. It is
    # recorded here because it is the obvious next optimisation and it
    # is a trap.
    #
    # The idea was sound. Only the LAST `period` entries of the three
    # rolling-mean series are ever read -- they are combined into dx
    # and reduced by _rolling_mean_last over exactly that window --
    # so slicing the inputs to the last 2*period+1 raw bars turns three
    # O(n*period) full-series means into three O(period^2) ones.
    #
    # It lost because the call sites are small. backtest_engine.py
    # only calls this on the 5m and 15m aggregates (240 and 80 bars),
    # never on the 1500-bar 1m window -- that one reads the
    # precomputed `series` dict and goes around this function
    # entirely. Direct timing, profiler off:
    #
    #     n=80    tail 0.62x of full      <- 1.6x SLOWER
    #     n=120   tail 0.88x of full      <- 1.1x slower
    #     n=1500  tail 1.5x  of full      <- faster, and never reached
    #
    # Below ~n=300 the slicing, the three extra `np.diff`/copy passes
    # and the narrower strided window cost more than the truncated
    # means save. cProfile made it look like a 1.94 s win because it
    # attributes every allocation inside `_rolling_full` to whichever
    # caller happens to be on the stack; the real cost is ~0.7-1.2 ms
    # per call, so 634 calls is 2-4% of a 20.7 s leg, not 9%.
    #
    # Two further costs, both disqualifying on their own:
    #
    #   * It is not bit-identical. Same numbers, different
    #     reassociation -- worst case 1.6e-13 RELATIVE over 80
    #     randomised shapes, ~700 mantissa ULPs. That is four orders
    #     inside the 1e-9 numpy-vs-pandas contract (tests/
    #     test_indicator_numpy_equiv.py), so it was defensible on
    #     correctness grounds, but it is a real numerical change and
    #     would have to be disclosed in every round it touched.
    #   * The tail window has a cliff. `_rolling_full` pads with NaN
    #     for the warm-up, so cutting the input `period` bars short
    #     turns a defined number into None. Earlier cuts are safe by
    #     one bar of slack; later cuts are not.
    #
    # The full series stays. The 15-20 s it costs is ~3% of a leg, and
    # the walk-forward double-count fix already removed 2.5x of work
    # from the actual bottleneck.
    #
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
    element-wise combinations.

    2026-10-03, ROUND 1: a prefix-sum version was tried here and
    REVERTED. It was 18-32x faster and bit-identical on real BTC
    candles, but 2.98e-09 off on synthetic series -- one ulp-of-a-
    candle from the 1e-9 numpy-vs-pandas contract -- so it was not
    worth 15 s.

    The old note here said the answer was "a Kahan-compensated prefix
    sum". That was WRONG and is corrected below by measurement.

    2026-10-03, ROUND 2: the 15 s is recovered WITHOUT changing a
    single bit, because it was never in the arithmetic. Splitting the
    old body at n=240, period=14:

        np.full(n, nan)                     2.2 us
        sliding_window_view(values, p)     21.6 us   <- computes NOTHING
        view.mean(axis=1)                  13.8 us
        ---------------------------------------------
        total                              50.6 us

    `sliding_window_view` was 43% of the body and is pure array-
    descriptor construction -- it validates shapes and strides and
    then hands back a view. `as_strided` builds the identical view
    without the validation. And `np.add.reduce` reduces the same values
    in the same order as `mean`, which then divides by the count.

    Both are layout and dispatch changes, not numeric ones. Verified
    BIT-IDENTICAL -- `array_equal(..., equal_nan=True)`, not allclose
    -- over 10 datasets (normal, constant, tiny spread, 1e12/1e-6
    alternating, 10**U(-8,8), zero-riddled, and n<period edge cases)
    x periods {3, 14, 20, 50}: 0 mismatches.

    Measured, interleaved A/B/B/A so drift cannot favour either:

        n=80    47.3 us -> 22.8 us   2.07x
        n=240   53.2 us -> 28.4 us   1.87x
        n=1500 100.0 us -> 70.5 us   1.42x

    Three calls per _adx_last per candle, so ~75 us/candle recovered,
    or roughly 10 s over a 135k-candle leg. Same float64 bits.

    What was measured and REJECTED here, so it is not retried:

      * `ascontiguousarray(view).mean(axis=1)` -- bit-identical but
        0.55x. The copy costs more than the slow reduction path.
      * `np.add.reduce(view, axis=1)/period` alone, keeping
        sliding_window_view -- bit-identical but only 1.0x; the view
        construction is the part that hurts.
      * Neumaier-compensated prefix sum -- accurate to 2.9e-11
        instead of 3.2e-09, still NOT bit-identical, and 0.14x, i.e.
        seven times SLOWER than the original. The Python-level loop
        costs far more than the reduction it replaces.
    """
    values = np.asarray(values)
    n = values.shape[0]
    out = np.full(n, np.nan)
    if n < period:
        return out
    stride = values.strides[0]
    # Safe without bounds checking: the largest index this view can
    # touch is (n - period) + (period - 1) == n - 1, the last element
    # of `values`. as_strided does not check, so that arithmetic above
    # is the safety argument and it must stay true.
    view = np.lib.stride_tricks.as_strided(
        values,
        shape=(n - period + 1, period),
        strides=(stride, stride),
    )
    out[period - 1 :] = np.add.reduce(view, axis=1) / period
    return out

def _bollinger_last(closes, period, rank_window=200):
    if closes.shape[0] < period:
        return None
    mean = float(closes[-period:].mean())
    # pandas rolling().std() is sample std (ddof=1)
    std = float(np.std(closes[-period:], ddof=1))
    out = {
        "upper": float(mean + 2 * std),
        "middle": float(mean),
        "lower": float(mean - 2 * std),
    }

    # VOLATILITY REGIME (2026-11-03)
    # ------------------------------
    # Where the current band width sits inside its OWN recent history, as
    # a 0..1 percentile. A fade inside a compressed band and a fade
    # inside an expanded one are different trades, and ADX cannot tell
    # them apart -- ADX measures directionality, not the size of the
    # noise envelope a reversion trade has to be paid out of.
    #
    # Computed here rather than in the strategy because a strategy only
    # ever sees ONE bar: a percentile needs the history, and this is the
    # last place in the indicator path that still has it. Additive key,
    # so no existing consumer changes behaviour.
    n = closes.shape[0]
    hist = min(int(rank_window), n - period + 1)
    if hist >= 20:
        view = np.lib.stride_tricks.sliding_window_view(closes, period)
        means = view.mean(axis=1)
        stds = view.std(axis=1, ddof=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            widths = np.where(
                np.abs(means) > 0, 4.0 * stds / np.abs(means), 0.0
            )
        tail = widths[-hist:]
        current = float(tail[-1])
        if np.isfinite(current) and tail.shape[0] > 1:
            out["width"] = current
            out["width_pct_rank"] = float(
                (tail[:-1] <= current).sum()
            ) / float(tail.shape[0] - 1)

    return out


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
        return _ewm_series(values, span)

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

