"""The swing detector must stop rebuilding arrays from candle dicts.

`analysis["window_arrays"]` has existed since 2026-10-01 so consumers
could read the window as numpy slices of the archive arrays instead of
re-extracting floats from dicts every candle. The swing detector kept
doing exactly that, twice, once per candle, over a 1500-candle window.

Passing those arrays in is a copy removed, not a number changed -- both
paths read the same dicts. The contract pinned here is exact equality
of the returned swings, not a tolerance.
"""

import numpy as np
import pytest

from decision.structure.swing_detector import SwingDetector


def _candles(n=1500, seed=17):
    rng = np.random.default_rng(seed)
    highs = 100.0 + rng.normal(0, 1.0, n).cumsum()
    lows = highs - rng.uniform(0.1, 2.0, n)
    return [
        {"high": float(h), "low": float(lo)}
        for h, lo in zip(highs, lows)
    ]


def _arrays(candles):
    return (
        np.array([c.get("close", c["high"]) for c in candles], dtype=float),
        np.array([c["high"] for c in candles], dtype=float),
        np.array([c["low"] for c in candles], dtype=float),
    )


# (0, 0) is deliberately absent: `_side_agg` returns None for size 0
# and the mask arithmetic then raises TypeError. That is a PRE-EXISTING
# crash in the detector, unrelated to the zero-copy change, and is left
# alone here rather than quietly fixed inside a test.
@pytest.mark.parametrize("left,right", [(3, 3), (1, 1), (5, 2), (4, 7), (2, 5)])
def test_zero_copy_path_matches_the_listcomp_path_exactly(left, right):
    candles = _candles()
    detector = SwingDetector()

    from_dicts = detector.detect(candles, left=left, right=right)
    from_arrays = detector.detect(
        candles, left=left, right=right, window_arrays=_arrays(candles)
    )
    assert from_arrays == from_dicts


def test_zero_copy_path_actually_finds_swings():
    """Guard against both paths being trivially empty."""
    result = SwingDetector().detect(_candles(), window_arrays=_arrays(_candles()))
    assert result["highs"], "no swing highs found -- the test is vacuous"
    assert result["lows"], "no swing lows found -- the test is vacuous"


def test_wrong_sized_arrays_fall_back_instead_of_misbehaving():
    """A stale window must give the old answer, not a silently wrong mask."""
    candles = _candles()
    detector = SwingDetector()
    expected = detector.detect(candles)

    close, high, low = _arrays(candles)
    for bad in (
        (close[:10], high[:10], low[:10]),          # too short
        (close, high, low[:10]),                    # mismatched halves
        (close,),                                   # not enough entries
        None,
    ):
        assert detector.detect(candles, window_arrays=bad) == expected


def test_caller_supplied_arrays_are_not_mutated():
    """The detector must treat caller memory as read-only.

    `_side_agg`'s right branch calls .astype(copy=True), but a future
    edit that writes into `highs` in place would corrupt the ARCHIVE
    arrays -- every later candle reads the same slices.
    """
    candles = _candles()
    close, high, low = _arrays(candles)
    before = (high.copy(), low.copy())
    SwingDetector().detect(candles, window_arrays=(close, high, low))
    assert np.array_equal(high, before[0]), "highs were mutated"
    assert np.array_equal(low, before[1]), "lows were mutated"


def test_analysis_service_passes_the_window_arrays():
    import inspect

    from app.services import analysis_service

    source = inspect.getsource(analysis_service.AnalysisService.analyze)
    assert "window_arrays" in source, (
        "the analysis service builds window_arrays but does not hand "
        "them to the swing detector -- the zero-copy win is not wired"
    )
    assert "window_arrays=" in source, (
        "swing.detect() must be called with window_arrays=..., not bare "
        "detect(candles)"
    )


def test_fewer_candles_than_the_window_still_short_circuits():
    detector = SwingDetector()
    candles = [{"high": 1.0, "low": 0.5} for _ in range(4)]
    assert detector.detect(candles, window_arrays=_arrays(candles)) == {
        "highs": [], "lows": []
    }