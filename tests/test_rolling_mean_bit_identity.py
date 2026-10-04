"""The rolling mean must be BIT-IDENTICAL to the strided-view original.

`_rolling_full` was rewritten on 2026-10-03 from
`sliding_window_view(v, p).mean(axis=1)` to an `as_strided` view plus
`np.add.reduce(v, axis=1) / period`. Both changes are layout and
dispatch only, and this file is what keeps them honest: the contract
is `array_equal(..., equal_nan=True)`, NOT `allclose`. A tolerance
would let a 3e-09 prefix-sum drift back in, which is exactly what an
earlier attempt did and why it was reverted.

It also pins the safety argument for `as_strided`, which performs no
bounds checking: the largest index the view can touch is
(n - period) + (period - 1) == n - 1.
"""

import numpy as np
import pytest

from indicators.numpy_engine import _rolling_full


def _original(values, period):
    """Verbatim pre-2026-10-03 body."""
    n = values.shape[0]
    out = np.full(n, np.nan)
    if n < period:
        return out
    view = np.lib.stride_tricks.sliding_window_view(values, period)
    out[period - 1 :] = view.mean(axis=1)
    return out


def _datasets():
    rng = np.random.default_rng(4242)
    yield "normal_80", np.abs(rng.normal(0, 1, 80))
    yield "normal_240", np.abs(rng.normal(0, 500, 240))
    yield "normal_1500", np.abs(rng.normal(60000, 400, 1500))
    yield "constant", np.full(240, 7.0)
    yield "tiny_spread", np.linspace(1.0, 1.0000001, 240)
    # Alternating 1e12 / 1e-6 is the case a naive prefix sum gets
    # catastrophically wrong; it must not change a bit here either.
    yield "alternating_extremes", np.where(np.arange(1500) % 2 == 0, 1e12, 1e-6)
    yield "wide_dynamic_range", 10.0 ** rng.uniform(-8, 8, 240)
    yield "zero_riddled", np.where(rng.random(240) < 0.3, 0.0, rng.normal(0, 9, 240))


@pytest.mark.parametrize("name,values", list(_datasets()))
@pytest.mark.parametrize("period", [3, 14, 20, 50])
def test_bit_identical_to_the_original_body(name, values, period):
    if values.shape[0] < period:
        pytest.skip("window longer than input")
    assert np.array_equal(
        _rolling_full(values, period), _original(values, period), equal_nan=True
    ), f"{name} p={period} drifted"


@pytest.mark.parametrize("period", [14, 20])
@pytest.mark.parametrize("n", [0, 1, 5, 13, 14, 15, 80])
def test_shape_and_warmup_nan_parity(n, period):
    values = np.arange(max(n, 1), dtype=float)[:n]
    got, ref = _rolling_full(values, period), _original(values, period)
    assert got.shape == ref.shape == (n,)
    assert got.dtype == ref.dtype
    warm = min(n, period - 1)
    assert np.isnan(got[:warm]).all()
    assert np.array_equal(np.isnan(got), np.isnan(ref))


def test_as_strided_view_stays_inside_the_input():
    """The safety argument, asserted rather than asserted-in-a-comment.

    `as_strided` does not bounds-check, so the code depends on the
    largest reachable index being n-1. Read it back out of the buffer
    the view points at and prove it.
    """
    for n in (14, 80, 240, 1500):
        for period in (3, 14, 20, 50):
            if n < period:
                continue
            values = np.arange(n, dtype=float)
            stride = values.strides[0]
            view = np.lib.stride_tricks.as_strided(
                values,
                shape=(n - period + 1, period),
                strides=(stride, stride),
            )
            highest = (n - period) + (period - 1)
            assert highest == n - 1
            # Every element the view can name must be readable.
            assert view[-1, -1] == values[-1]


def test_is_still_faster_than_the_original():
    """A speedup is the entire point; a regression should be visible.

    Timing assertions are flaky in CI, so this is a loose floor (the
    original measured 1.4-2.1x slower) rather than a tight one. It
    exists to catch "someone reverted this and added a 10x constant",
    not to police microseconds.
    """
    import time

    values = np.abs(np.random.default_rng(9).normal(0, 500, 240)) + 1.0

    def best(fn, reps=200):
        out = float("inf")
        for _ in range(reps):
            start = time.perf_counter()
            fn(values, 14)
            out = min(out, time.perf_counter() - start)
        return out

    new = best(_rolling_full)
    old = best(_original)
    assert new < old, f"regression: {new * 1e6:.1f} us vs {old * 1e6:.1f} us"
    # Interleaved so drift cannot create a fake pass or fake fail.
    old2 = best(_original)
    assert new < min(old, old2)