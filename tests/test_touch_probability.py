"""Barrier-touch probability tests (drifted Brownian first passage)."""

import pytest

from decision.risk.touch_probability import (
    estimate_drift_vol,
    touch_probability,
    touch_probability_from_window,
)


def test_driftless_probability_is_distance_proportional():
    # mu = 0: P = b / (a + b) — the martingale result.
    # BUY from 100, target 102 (a=2), stop 99 (b=1) -> 1/3.
    assert touch_probability(
        "BUY", 100, 102, 99, mu=0, sigma=1
    ) == pytest.approx(1.0 / 3.0)


def test_positive_drift_raises_buy_probability():
    flat = touch_probability("BUY", 100, 102, 99, mu=0.0, sigma=1.0)
    up = touch_probability("BUY", 100, 102, 99, mu=0.2, sigma=1.0)
    assert up > flat


def test_negative_drift_lowers_buy_probability():
    down = touch_probability("BUY", 100, 102, 99, mu=-0.2, sigma=1.0)
    flat = touch_probability("BUY", 100, 102, 99, mu=0.0, sigma=1.0)
    assert down < flat


def test_sell_side_mirrors_buy_side():
    # mu is the PRICE drift: a BUY favors positive drift, a SELL
    # favors negative drift. Mirror geometry + mirrored drift -> the
    # same first-passage probability.
    buy_up = touch_probability("BUY", 100, 102, 99, mu=0.2, sigma=1.0)
    sell_down = touch_probability("SELL", 100, 98, 101, mu=-0.2, sigma=1.0)
    assert buy_up == pytest.approx(sell_down)


def test_strong_drift_far_tails_saturate_toward_zero_or_one():
    # Extreme drift: the first-passage values sit within ~1e-9 of the
    # bounds (1 - e^-20-scale residuals), effectively 1 and 0.
    up = touch_probability("BUY", 100, 102, 99, mu=10.0, sigma=1.0)
    down = touch_probability("BUY", 100, 102, 99, mu=-10.0, sigma=1.0)
    assert up > 1.0 - 1e-8
    assert down < 1e-8


def test_zero_sigma_with_drift_is_deterministic():
    assert touch_probability("BUY", 100, 102, 99, mu=0.5, sigma=0.0) == 1.0
    assert touch_probability("BUY", 100, 102, 99, mu=-0.5, sigma=0.0) == 0.0
    assert touch_probability("BUY", 100, 102, 99, mu=0.0, sigma=0.0) == 1 / 3


def test_invalid_inputs_return_neutral_half():
    assert touch_probability("BUY", None, 102, 99) == 0.5
    assert touch_probability("HOLD", 100, 102, 99, mu=0.1, sigma=1.0) == 0.5
    # Target on the wrong side -> no valid barrier -> neutral.
    assert touch_probability("BUY", 100, 99, 101, mu=0.1, sigma=1.0) == 0.5


def test_estimate_drift_vol_scales_with_price():
    candles = [{"close": 100.0 + 0.1 * (i % 3)} for i in range(50)]
    mu, sigma = estimate_drift_vol(candles)
    assert mu > 0  # upward drift in the pattern
    assert sigma > 0
    # Absolute units at ~100 price level.
    assert sigma < 5.0


def test_estimate_drift_vol_needs_history():
    assert estimate_drift_vol([]) == (0.0, 0.0)
    assert estimate_drift_vol([{"close": 1.0}] * 5) == (0.0, 0.0)


def test_window_convenience_uses_recent_returns():
    candles = [{"close": 100.0 + i * 0.05} for i in range(60)]
    probability = touch_probability_from_window(
        "BUY", 100.0, 104.0, 99.0, candles
    )
    # Positive drift: the upward target is more likely than pure luck.
    assert probability > 2.0 / 5.0  # > the driftless b/(a+b)
    assert 0.0 < probability <= 1.0