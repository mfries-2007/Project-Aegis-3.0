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


class TestEngineRecorderKwargContract:
    """Regression guard for the 2026-10-11 silent 0-row bug.

    The engine spreads `**_market_context_kwargs(...)` into
    research_hook.capture(), adding `context` to the 14 explicit kwargs.
    ResearchRecorder.capture() did NOT accept `context`, so every call
    raised TypeError -- which research_hook.capture() swallows BY DESIGN
    (a diagnostic must never break a live trade). The result: every
    research scan silently recorded ZERO rows, for every symbol, for a
    week. The XRP 0-byte corpus was the visible symptom.

    The failure is invisible in normal operation because the exception
    is eaten. These tests make it LOUD by asserting the contract that
    was actually violated.
    """

    # The 14 explicit kwargs decision_engine passes, plus the `context`
    # key that _market_context_kwargs() spreads in. If the engine adds
    # another key, TEST_ENGINE_SENDS_CONTEXT_AND_RECORDER_ACCEPTS_IT
    # catches the drift via inspect.signature below.
    ENGINE_KWARGS = {
        "symbol": "XRPUSD", "trade_mode": "SWING", "price": 1.40,
        "side": "BUY", "strategy": "XRP Order Block", "confidence": 80,
        "structural_sl": 1.39, "structural_tp": 1.42,
        "stop_fraction": 0.0071, "tp_fraction": 0.021,
        "fee_wall_ok": True, "tp_floor_ok": True, "structural_ok": True,
        "time": 1_000_000,
        "context": {"market_return_1": 0.0, "rsi_14": 55.0,
                    "atr_pct": 0.001, "hour_utc": 9, "day_of_week": 1},
    }

    def _engine_capture_call_source(self):
        """Extract the capture( call from decision_engine.py source.

        Read-only introspection of the LIVE call site, so this test
        tracks the engine rather than duplicating a frozen copy of it.
        """
        import inspect
        from decision import decision_engine
        src = inspect.getsource(decision_engine)
        start = src.index("_research_hook.capture(")
        # Walk to the close paren that matches capture('s opening paren.
        # Decrement BEFORE the zero-check: the opening '(' pushes depth
        # to 1, and the matching ')' is the one that brings it back to 0.
        depth = 0
        for i in range(start + len("_research_hook.capture"), len(src)):
            ch = src[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return src[start:i]
        raise AssertionError("could not isolate the capture() call site")

    def test_engine_capture_site_still_exists(self):
        """If the hook is ever removed, this contract test goes stale."""
        call = self._engine_capture_call_source()
        assert "_market_context_kwargs" in call, (
            "decision_engine no longer spreads _market_context_kwargs "
            "into research_hook.capture(). The market-context schema "
            "extension (2026-10-04) has moved; update this test and "
            "ResearchRecorder.capture() together."
        )

    def test_recorder_accepts_every_kwarg_the_engine_sends(self):
        """THE regression: capture() must accept context= without raising.

        A TypeError here is swallowed by research_hook, so it would
        silently empty every corpus. Asserting the signature directly is
        the only way to make that failure loud.
        """
        import inspect
        sig = inspect.signature(ResearchRecorder.capture)
        params = set(sig.parameters) - {"self"}
        # accepts **kwargs -> forward-compatible by construction
        accepts_var_kw = any(
            p.kind is inspect.Parameter.VAR_KEYWORD
            for p in sig.parameters.values()
        )
        if accepts_var_kw:
            return
        missing = set(self.ENGINE_KWARGS) - params
        assert not missing, (
            f"ResearchRecorder.capture() is missing {sorted(missing)} "
            f"that decision_engine passes. Every one of these raises "
            f"TypeError, which research_hook swallows -- silently "
            f"recording 0 rows for EVERY symbol. This is the 2026-10-11 "
            f"bug; add the parameter(s) before merging."
        )

    def test_capture_with_context_records_a_row(self):
        """End-to-end: engine-shaped kwargs must store exactly one row."""
        research_hook.clear()
        rec = ResearchRecorder(_candles(5), horizon=10)
        prev = research_hook.set_recorder(rec)
        try:
            ok = research_hook.capture(**self.ENGINE_KWARGS)
        finally:
            research_hook.set_recorder(prev)

        assert ok is True, (
            "research_hook.capture() returned False, meaning it SWALLOWED "
            "an exception. With a real ResearchRecorder installed that "
            "must never happen -- a swallowed error here is precisely how "
            "the 2026-10-11 bug emptied every corpus silently."
        )
        assert len(rec.candidates) == 1, (
            f"expected 1 recorded candidate, got {len(rec.candidates)}. "
            "Zero rows with a live recorder is the silent-failure shape."
        )
        row = rec.candidates[0]
        assert row["context"] == self.ENGINE_KWARGS["context"], (
            "market context must be stored on the row, not dropped"
        )

    def test_capture_without_context_still_records(self):
        """Back-compat: a caller that sends no context must not break."""
        research_hook.clear()
        rec = ResearchRecorder(_candles(5), horizon=10)
        prev = research_hook.set_recorder(rec)
        try:
            kw = {k: v for k, v in self.ENGINE_KWARGS.items() if k != "context"}
            ok = research_hook.capture(**kw)
        finally:
            research_hook.set_recorder(prev)
        assert ok is True
        assert len(rec.candidates) == 1
        assert rec.candidates[0].get("context") is None, (
            "an absent context must read back as None so consumers can "
            "distinguish 'not captured' from 'captured but defaulted'"
        )

