"""Tests for tools/donchian_range_scan.py — the Donchian range instrument.

The scan exists to support one load-bearing claim, written into
docs/ROUND_CHANGES.md on 2026-10-02:

    a breakout is viable  <=>  ATR% >= MIN_STOP_FRACTION / STOP_ATR_MULT
                            OR  penetration >= MIN_STOP_FRACTION / 0.75

i.e. the fee wall is a two-branch DISJUNCTION (either high volatility or a
deep close clears costs), not a blunt cost rule. Measured over the whole
136k-candle archive: 286 of 18,419 breakouts are viable, and 100% of the
ones satisfying either branch are viable.

These tests pin that arithmetic and the bucketing helpers. If someone
lowers MIN_STOP_FRACTION or STOP_ATR_MULT, the documented thresholds
MOVE with them, because the tool derives them from the live constants
rather than restating them — that is the point, and it is asserted here so
a future edit cannot quietly desynchronise the doc from the code.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from strategy.donchian_breakout import (  # noqa: E402
    MIN_STOP_FRACTION,
    STOP_ATR_MULT,
)
from tools.donchian_range_scan import (  # noqa: E402
    _band_index,
    _depth_band,
    _percentile_bands,
    scan,
)

# The depth branch: 0.75 x penetration >= MIN_STOP_FRACTION x close,
# expressed in basis points of price.
DEPTH_BRANCH_BPS = 1e4 * MIN_STOP_FRACTION / 0.75
# The ATR branch: STOP_ATR_MULT x ATR >= MIN_STOP_FRACTION x close.
ATR_BRANCH = MIN_STOP_FRACTION / STOP_ATR_MULT


def _candles(n, high, low, close, start=1_700_000_000, step=60):
    out = []
    for i in range(n):
        out.append(
            {
                "time": start + i * step,
                "open": close,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1.0,
            }
        )
    return out


def _with_breakout(n, breakout_close, high=100.05, low=99.95, close=100.0):
    """Flat, calm tape with one breakout candle appended."""
    cs = _candles(n, high, low, close)
    cs.append(
        {
            "time": cs[-1]["time"] + 60,
            "open": close,
            "high": breakout_close,
            "low": low,
            "close": breakout_close,
            "volume": 1.0,
        }
    )
    return cs


class TestBranchThresholds:
    def test_depth_branch_is_33bps_at_current_constants(self):
        # 0.0025 / 0.75 = 0.003333... = 33.3 bps
        assert abs(DEPTH_BRANCH_BPS - 33.333) < 0.01

    def test_atr_branch_is_0_167pct_at_current_constants(self):
        # 0.0025 / 1.5 = 0.001667
        assert abs(ATR_BRANCH - 0.0016667) < 1e-6

    def test_thresholds_are_derived_not_hardcoded(self):
        """The tool must track the strategy constants, not restate them."""
        from tools import donchian_range_scan as mod

        assert mod.MIN_STOP_FRACTION == MIN_STOP_FRACTION
        assert mod.STOP_ATR_MULT == STOP_ATR_MULT


class TestBucketing:
    def test_percentile_bands_are_equal_count(self):
        values = list(range(100))
        bands = 4
        edges = _percentile_bands(values, bands)
        counts = [0] * bands
        for v in values:
            counts[_band_index(v, edges)] += 1
        assert counts == [25, 25, 25, 25], counts

    def test_degenerate_edges_do_not_create_empty_buckets(self):
        # 90 of 100 identical values: a naive split would emit repeated
        # edges and an empty bucket, silently dropping those bars.
        values = [1] * 90 + list(range(10))
        edges = _percentile_bands(values, 5)
        assert edges == sorted(set(edges)), edges

    def test_depth_band_edges(self):
        assert _depth_band(1.0) == 0        # <= 5bps
        assert _depth_band(5.0) == 0        # boundary is inclusive
        assert _depth_band(6.0) == 1        # 5-10bps
        assert _depth_band(100.0) == 5      # > 80bps


class TestScanViability:
    """The core claim, on synthetic candles where the answer is known."""

    def test_shallow_breakout_in_calm_tape_is_rejected(self):
        # ATR ~ 0.1 on 100 = 0.1% (below the 0.167% ATR branch); a 1bps
        # close past the channel cannot clear the wall from depth either.
        rows, meta = scan(_with_breakout(80, 100.06), horizon=3)
        assert meta["breakouts"] == 1, rows
        assert rows[0]["passed"] is False
        assert rows[0]["atr_pct"] < ATR_BRANCH
        assert rows[0]["penetration_bps"] < DEPTH_BRANCH_BPS

    def test_deep_breakout_in_calm_tape_passes(self):
        # Same calm tape, but a 35bps close past the channel clears the
        # depth branch (>= 33.3bps) even though ATR does not.
        rows, meta = scan(_with_breakout(80, 100.40), horizon=3)
        assert meta["breakouts"] == 1, rows
        assert rows[0]["passed"] is True
        assert rows[0]["atr_pct"] < ATR_BRANCH, "ATR branch must NOT be the reason"
        assert rows[0]["penetration_bps"] >= DEPTH_BRANCH_BPS

    def test_high_volatility_breakout_passes_on_the_atr_branch(self):
        # Wide bars so ATR alone clears the wall. The channel high is the
        # 100.4 high of the preceding bars, so the breakout close must sit
        # just above THAT (not above 100.0) — and it lands only 10bps past
        # it, far inside the 33bps depth branch. ATR is the only branch
        # that can save this one.
        rows, _ = scan(
            _with_breakout(80, 100.50, high=100.4, low=99.6), horizon=3
        )
        assert rows, "no breakout detected"
        assert rows[0]["passed"] is True
        assert rows[0]["atr_pct"] >= ATR_BRANCH
        assert rows[0]["penetration_bps"] < DEPTH_BRANCH_BPS, (
            "this case must NOT be rescued by depth"
        )

    def test_no_breakout_when_close_stays_inside_the_channel(self):
        rows, meta = scan(_candles(80, 100.05, 99.95, 100.0), horizon=3)
        assert rows == []
        assert meta["breakouts"] == 0
        assert meta["inside_channel"] > 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit("run with pytest")