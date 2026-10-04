"""Tests for the fee-free research capture path.

PINS
----
1. The hook is a NO-OP unless a recorder is installed. This is the
   single most important property: the hook lives inside
   DecisionEngine.decide, which every live trade goes through. If it
   captured by default, a research run would leak into trading.

2. Labels come from walking FORWARD from the candidate's own entry
   bar. No look-ahead: a candle before the candidate can never change
   its outcome.

3. Within a single bar, the STOP is assumed to come before the
   TARGET. We cannot know the intrabar path, and assuming the worse
   outcome keeps the labels honest instead of flattering.

4. Candidates are classified by WHICH rule refused them, not merely
   counted. "fee wall", "TP floor" and "strategy proposed nothing"
   are three different diagnoses that look identical downstream.
"""

import pytest

from backtesting.research_recorder import ResearchRecorder
from decision import research_hook


def _candles(rows):
    return [{"time": 1_000_000 + i * 60, "open": 100.0, "high": 100.0,
             "low": 100.0, "close": 100.0, "volume": 1.0} for i in range(rows)]


def _Bar(t, high, low):
    """Candle dicts, matching the shape the recorder indexes."""
    return {"time": t, "open": (high + low) / 2, "high": high, "low": low,
            "close": (high + low) / 2, "volume": 1.0}


class TestHookIsInertByDefault:
    def test_no_recorder_means_capture_is_a_noop(self):
        research_hook.clear()
        assert research_hook.get_recorder() is None
        assert research_hook.capture(symbol="X") is False

    def test_set_and_restore_round_trip(self):
        research_hook.clear()

        class R:
            def __init__(self):
                self.seen = []

            def capture(self, **kw):
                self.seen.append(kw)

        first, second = R(), R()
        prev = research_hook.set_recorder(first)
        assert prev is None
        assert research_hook.get_recorder() is first

        research_hook.set_recorder(second)
        assert research_hook.get_recorder() is second

        research_hook.set_recorder(prev)
        assert research_hook.get_recorder() is None
        research_hook.clear()

    def test_a_raising_recorder_never_propagates(self):
        """A diagnostic must not be able to break live trading."""

        class Boom:
            def capture(self, **kw):
                raise RuntimeError("boom")

        research_hook.clear()
        research_hook.set_recorder(Boom())
        try:
            assert research_hook.capture(symbol="X") is False
        finally:
            research_hook.clear()


class TestLabelling:
    def _rec(self, bars, horizon=20):
        return ResearchRecorder(bars, horizon=horizon)

    def test_target_hit_labels_a_win(self):
        bars = [_Bar(1_000_000, 100, 100), _Bar(1_000_060, 100, 100),
                _Bar(1_000_120, 105, 100)]
        rec = self._rec(bars)
        label = rec.label({"time": 1_000_000, "entry": 100.0, "stop": 99.0,
                           "target": 102.0, "side": "BUY"})
        assert label["outcome"] == "target"

    def test_stop_hit_labels_a_loss(self):
        bars = [_Bar(1_000_000, 100, 100), _Bar(1_000_060, 100, 98)]
        rec = self._rec(bars)
        label = rec.label({"time": 1_000_000, "entry": 100.0, "stop": 99.0,
                           "target": 102.0, "side": "BUY"})
        assert label["outcome"] == "stop"

    def test_stop_wins_when_barely_touched_in_one_bar(self):
        """The conservative assumption. A bar whose range covers both
        levels is genuinely ambiguous, and labelling it a win would
        inflate every strategy's measured edge."""
        bars = [_Bar(1_000_000, 100, 100),
                _Bar(1_000_060, 103, 97)]   # covers target 102 and stop 99
        rec = self._rec(bars)
        label = rec.label({"time": 1_000_000, "entry": 100.0, "stop": 99.0,
                           "target": 102.0, "side": "BUY"})
        assert label["outcome"] == "stop"

    def test_unresolved_when_horizon_expires(self):
        bars = [_Bar(1_000_000 + i * 60, 100.0, 100.0) for i in range(30)]
        rec = self._rec(bars, horizon=5)
        label = rec.label({"time": 1_000_000, "entry": 100.0, "stop": 99.0,
                           "target": 102.0, "side": "BUY"})
        assert label["outcome"] == "unresolved"

    def test_no_lookahead_bars_before_entry_are_ignored(self):
        """A huge move BEFORE the candidate must not colour its label."""
        pre = [_Bar(1_000_000, 500, 1)]      # enormous prior bar
        post = [_Bar(1_000_060, 105, 100)]   # reaches the 102 target
        rec = self._rec(pre + post)
        label = rec.label({"time": 1_000_060, "entry": 100.0, "stop": 99.0,
                           "target": 102.0, "side": "BUY"})
        assert label["outcome"] == "target", "prior bars must not be read"

    def test_mfe_is_in_r_multiples(self):
        bars = [_Bar(1_000_000, 100, 100), _Bar(1_000_060, 105, 100)]
        rec = self._rec(bars)
        label = rec.label({"time": 1_000_000, "entry": 100.0, "stop": 98.0,
                           "target": 120.0, "side": "BUY"})
        # risk = 2.0, high 105 -> favourable 5.0 -> 2.5R
        assert label["mfe_r"] == pytest.approx(2.5)

    def test_short_side_is_mirrored(self):
        bars = [_Bar(1_000_000, 100, 100), _Bar(1_000_060, 100, 95)]
        rec = self._rec(bars)
        label = rec.label({"time": 1_000_000, "entry": 100.0, "stop": 101.0,
                           "target": 98.0, "side": "SELL"})
        assert label["outcome"] == "target"

    def test_degenerate_geometry_returns_none(self):
        rec = self._rec(_candles(5))
        assert rec.label({"time": 1_000_000, "entry": 100.0, "stop": 100.0,
                          "target": 101.0, "side": "BUY"}) is None
        assert rec.label({"time": 1_000_000, "entry": None, "stop": 1.0,
                          "target": 2.0, "side": "BUY"}) is None


class TestRefusalDiagnosis:
    def _row(self, **kw):
        # Mirrors ResearchRecorder.capture()'s signature exactly --
        # `trade_mode`, not `mode`, and no duplicated `time` key.
        base = {
            "symbol": "X", "trade_mode": "SWING", "price": 100.0,
            "side": "BUY", "strategy": "S", "confidence": 70,
            "structural_sl": None, "structural_tp": None,
            "stop_fraction": 0.0, "tp_fraction": 0.0,
            "fee_wall_ok": False, "tp_floor_ok": False,
            "structural_ok": False, "time": 1,
        }
        base.update(kw)
        return base

    def test_each_rule_is_named_separately(self):
        rec = ResearchRecorder(_candles(3))
        rec.capture(**self._row())
        rec.capture(**self._row(structural_sl=99.9, structural_tp=101.0,
                                fee_wall_ok=False, structural_ok=True))
        rec.capture(**self._row(structural_sl=99.9, structural_tp=101.0,
                                fee_wall_ok=True, tp_floor_ok=False,
                                structural_ok=True))
        reasons = {c.get("refused_by") for c in rec.candidates}
        assert reasons == {"no_geometry", "fee_wall", "tp_floor"}

    def test_empty_report_does_not_crash(self):
        rec = ResearchRecorder(_candles(3))
        report = rec.report([])
        assert report["candidates"] == 0
        for key in ("targets", "stops", "unresolved", "win_rate"):
            assert key in report