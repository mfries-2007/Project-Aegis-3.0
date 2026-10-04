"""ADX Pullback EMA optimisation — equivalence (2026-10-02).

Profiling a 2,500-candle SWING slice put 5.4s of an 11.4s run inside
`_ema`, which is why SWING ran at 61-75 ms/candle against SCALP's
12-16. The cause was rebuilding highs/lows/closes from 1,500 dicts on
every call when the caller already had them in `window_arrays`.

The optimisation reuses those arrays. A pure-numpy recurrence was also
tried and REJECTED — Python-level iteration is slower than pandas' C
loop (0.787 vs 0.468 ms/call) — so pandas stays.

These tests pin the property that makes it safe: the optimised version
returns EXACTLY the value the previous one did. A 2.5x speedup that
quietly shifts an indicator is a worse bug than the slowness.
"""

import numpy as np
import pandas as pd
import pytest

from strategy.adx_pullback import EMA_PERIOD, _ema


def _previous_ema(candles, period):
    """The implementation as it stood before the optimisation."""
    closes = np.fromiter(
        (c["close"] for c in candles), dtype=float, count=len(candles)
    )
    k = 2.0 / (period + 1)
    ext = np.concatenate(([closes[:period].mean()], closes[period:]))
    return float(pd.Series(ext).ewm(alpha=k, adjust=False).mean().iloc[-1])


def _synthetic(n=1500, seed=7):
    rng = np.random.default_rng(seed)
    closes = 86_000.0 + np.cumsum(rng.normal(0, 12, n))
    return [
        {"time": 1_700_000_000 + i * 60, "open": float(c),
         "high": float(c) + 5, "low": float(c) - 5, "close": float(c),
         "volume": 1.0}
        for i, c in enumerate(closes)
    ]


def _closes_of(candles):
    return np.fromiter(
        (c["close"] for c in candles), dtype=float, count=len(candles)
    )


@pytest.mark.parametrize("n", [1500, 900, 300, 120, 60])
def test_reusing_arrays_is_exactly_equal(n):
    candles = _synthetic(n)
    expected = _previous_ema(candles, EMA_PERIOD)
    got = _ema(candles, EMA_PERIOD, closes=_closes_of(candles))
    assert got == expected


def test_fallback_path_without_arrays_is_also_exact():
    """Callers with no window_arrays must get the same number."""
    candles = _synthetic(800)
    assert _ema(candles, EMA_PERIOD) == _previous_ema(
        candles, EMA_PERIOD
    )


def test_both_paths_agree_with_each_other():
    candles = _synthetic(600)
    assert _ema(candles, EMA_PERIOD) == _ema(
        candles, EMA_PERIOD, closes=_closes_of(candles)
    )


def test_short_window_still_returns_none():
    candles = _synthetic(EMA_PERIOD)  # one short of period + 1
    assert _ema(candles, EMA_PERIOD, closes=_closes_of(candles)) is None
    assert _ema(candles, EMA_PERIOD) is None


def test_bad_closes_return_none_rather_than_raising():
    assert _ema([{"close": None}], EMA_PERIOD, closes=[1.0, None]) is None


def test_reuse_is_materially_faster(candles_module=None):
    """The whole point. Guarded generously because CI boxes are noisy;
    a regression to rebuilding arrays would blow well past this."""
    import time

    candles = _synthetic(1500)
    closes = _closes_of(candles)
    n = 60

    start = time.perf_counter()
    for _ in range(n):
        _ema(candles, EMA_PERIOD)
    slow = (time.perf_counter() - start) / n

    start = time.perf_counter()
    for _ in range(n):
        _ema(candles, EMA_PERIOD, closes=closes)
    fast = (time.perf_counter() - start) / n

    assert fast < slow, f"reuse {fast * 1000:.3f}ms not faster than {slow * 1000:.3f}ms"
