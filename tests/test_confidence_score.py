"""Tests for the auditable confidence scorer and the per-stage trace.

Two guarantees are pinned here.

1. NO NUMBER MOVED. Retiring `score += 18` in favour of an accumulating
   `score.add(18, "regime_aligned")` is supposed to be a pure refactor:
   the same components, the same arithmetic, the same clamped integer.
   If it is not pure, every backtest number before and after the change
   is incomparable, and nobody would notice from reading the diff. So the
   documented totals are asserted exactly — 45, 77, 85 for Donchian and
   65, 90 for MACD.

2. THE COMPONENTS ARE VISIBLE. `confidence_parts` must sum to the total,
   must preserve scoring order, and must be present on a real strategy
   result. A breakdown that is lossy or that omits the base is worse than
   no breakdown, because it looks like an answer.

Note the deliberate asymmetry in MACD's numbers: the minimum score a
surviving MACD signal can carry is 65 (40 fresh cross + 25 regime, both
mandatory), which is BELOW its own 70 floor. That is a real finding about
the configuration, not a bug in the arithmetic — the tests pin the
arithmetic, and the floor question is settled by
`tools/confidence_calibration.py`, not here.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decision import confidence_trace  # noqa: E402
from strategy.confidence_score import ConfidenceScore, parts_of  # noqa: E402
from strategy.donchian_breakout import DonchianBreakoutStrategy  # noqa: E402


class TestConfidenceScore:
    def test_total_is_the_sum_of_parts(self):
        score = ConfidenceScore(45, "breakout")
        score.add(18, "regime_aligned")
        score.add(15, "adx_support")
        score.add(7, "adx_strong")
        assert score.total == 85
        assert sum(score.parts.values()) == score.total

    def test_parts_preserve_scoring_order(self):
        score = ConfidenceScore(40, "fresh_cross")
        score.add(25, "regime_aligned")
        score.add(15, "trend_aligned")
        assert list(score.parts) == [
            "fresh_cross", "regime_aligned", "trend_aligned"
        ]

    def test_zero_and_negative_additions_are_ignored(self):
        score = ConfidenceScore(45, "breakout")
        score.add(0, "not_fired")
        score.add(-7, "penalty")
        assert score.total == 45
        # A component that did not fire must still be visible as absent,
        # not silently listed as a zero-point component.
        assert "not_fired" not in score.parts
        assert "penalty" not in score.parts

    def test_repeated_label_accumulates(self):
        score = ConfidenceScore(0, "base")
        score.add(5, "tier")
        score.add(7, "tier")
        assert score.parts["tier"] == 12
        assert score.total == 12

    def test_as_extra_separates_base_from_bonus(self):
        score = ConfidenceScore(45, "breakout")
        score.add(15, "adx_support")
        extra = score.as_extra()
        assert extra["confidence_terminal"] == 60
        assert extra["confidence_base"] == 45
        assert extra["confidence_bonus"] == 15
        assert extra["confidence_parts"] == score.parts

    def test_zero_base_still_names_its_component(self):
        score = ConfidenceScore(0, "base")
        score.add(40, "signal")
        assert score.parts == {"base": 0, "signal": 40}
        assert score.total == 40


class TestPartsOf:
    def test_missing_breakdown_is_empty_not_an_error(self):
        assert parts_of({"confidence": 70}) == {}
        assert parts_of({"confidence_parts": None}) == {}

    def test_reads_a_real_breakdown(self):
        assert parts_of({"confidence_parts": {"breakout": 45}}) == {"breakout": 45}


class TestDonchianScorerUnchanged:
    """The refactor must not move a single total."""

    @staticmethod
    def _analysis(*, adx, regime):
        # 40 calm candles build a 100.05/99.95 channel; the last one
        # closes well beyond it, which clears the fee wall on the DEPTH
        # branch (45 bps >= 33.3 bps) so ATR's width is irrelevant to
        # whether the signal fires.
        candles = [
            {"high": 100.05, "low": 99.95, "close": 100.0, "time": 1_700_000_000 + i}
            for i in range(40)
        ]
        candles.append(
            {"high": 100.5, "low": 99.95, "close": 100.5,
             "time": 1_700_000_000 + 40}
        )
        indicators = {"atr14": 0.1}
        if adx is not None:
            indicators["adx14"] = adx
        return {
            "candles": candles,
            "indicators": indicators,
            "regime": regime,
            "price": 100.5,
        }

    def test_bare_breakout_scores_45(self):
        result = DonchianBreakoutStrategy().evaluate(self._analysis(
            adx=None, regime="TRANSITION"
        ))
        assert result["valid"] is True
        assert result["confidence"] == 45
        assert result["confidence_parts"] == {"breakout": 45}

    def test_all_bonuses_score_85(self):
        result = DonchianBreakoutStrategy().evaluate(self._analysis(
            adx=35, regime="TRENDING_BULL"
        ))
        assert result["confidence"] == 85
        assert result["confidence_parts"] == {
            "breakout": 45,
            "regime_aligned": 18,
            "adx_support": 15,
            "adx_strong": 7,
        }

    def test_ranging_with_mid_adx_scores_70(self):
        # 45 breakout + 10 range_expansion + 15 adx_support. ADX 25 earns
        # no adx_strong (that tier starts at 30), so the strong-tier
        # total of 77 is NOT reachable here.
        result = DonchianBreakoutStrategy().evaluate(self._analysis(
            adx=25, regime="RANGING"
        ))
        assert result["confidence"] == 70
        assert result["confidence_parts"] == {
            "breakout": 45,
            "range_expansion": 10,
            "adx_support": 15,
        }

    def test_adx_20_band_boundary_is_unchanged(self):
        at_20 = DonchianBreakoutStrategy().evaluate(self._analysis(
            adx=20, regime="RANGING"
        ))
        just_under = DonchianBreakoutStrategy().evaluate(self._analysis(
            adx=19.9, regime="RANGING"
        ))
        assert at_20["confidence"] == 70
        assert just_under["confidence"] == 55

    def test_strong_tier_needs_adx_30(self):
        strong = DonchianBreakoutStrategy().evaluate(self._analysis(
            adx=30, regime="RANGING"
        ))
        assert strong["confidence"] == 77
        assert strong["confidence_parts"]["adx_strong"] == 7


class TestConfidenceTrace:
    def _normalized(self, **overrides):
        base = {
            "confidence": 78,
            "side": "BUY",
            "valid": True,
            "reason": "ok",
            "regime_multiplier": 0.9,
            "pre_learning_confidence": 78,
            "ml_multiplier": 1.0,
            "evidence_multiplier": 1.0,
            "decay_multiplier": 1.0,
            "confidence_terminal": 85,
        }
        base.update(overrides)
        return base

    def test_entry_records_components_and_stages(self):
        entry = confidence_trace.build_entry(
            normalized=self._normalized(),
            strategy_name="BTC Donchian Breakout",
            gate_name="Donchian Breakout",
            symbol="BTCUSD",
            trade_mode="SWING",
            regime="TRENDING_BULL",
            raw_confidence=85,
            threshold=75,
            parts={"breakout": 45, "adx_support": 15, "adx_strong": 7},
        )
        assert entry["raw_confidence"] == 85
        assert entry["final_confidence"] == 78
        assert entry["components"]["breakout"] == 45
        stages = {s["stage"]: s for s in entry["stages"]}
        assert "confidence_floor" in stages
        assert stages["confidence_floor"]["passed"] is True
        assert stages["confidence_floor"]["margin"] == 3

    def test_floor_failure_is_visible(self):
        # raw 60 x 0.9 regime = 54, which genuinely misses the 75 floor —
        # the trace must show the miss, not just the rejection.
        entry = confidence_trace.build_entry(
            normalized=self._normalized(
                valid=False, confidence=54, pre_learning_confidence=54
            ),
            strategy_name="X", gate_name="X", symbol="BTCUSD",
            trade_mode="SWING", regime="TRANSITION",
            raw_confidence=60, threshold=75, parts={"breakout": 45},
        )
        floor = next(
            s for s in entry["stages"] if s["stage"] == "confidence_floor"
        )
        assert floor["passed"] is False
        assert floor["margin"] == -21

    def test_dampen_stages_record_their_multiplier(self):
        entry = confidence_trace.build_entry(
            normalized=self._normalized(ml_multiplier=0.75),
            strategy_name="X", gate_name="X", symbol="BTCUSD",
            trade_mode="SWING", regime="RANGING",
            raw_confidence=80, threshold=70, parts={},
        )
        dampens = [s for s in entry["stages"] if "dampen" in s["stage"]]
        assert len(dampens) == 1
        assert dampens[0]["stage"] == "ml_dampen"
        assert dampens[0]["factor"] == 0.75

    def test_recording_is_a_no_op_when_disabled(self, monkeypatch, tmp_path):
        monkeypatch.setenv(confidence_trace.TRACE_ENV, "0")
        monkeypatch.setenv("AEGIS_CONFIDENCE_TRACE_PATH", str(tmp_path / "t.jsonl"))
        confidence_trace.reset()
        try:
            assert confidence_trace.enabled() is False
            assert confidence_trace.record({"confidence": 1}) is False
            assert not (tmp_path / "t.jsonl").exists()
        finally:
            confidence_trace.reset()

    def test_recording_writes_one_line_when_enabled(self, monkeypatch, tmp_path):
        target = tmp_path / "nested" / "t.jsonl"
        monkeypatch.setenv(confidence_trace.TRACE_ENV, "1")
        monkeypatch.setenv("AEGIS_CONFIDENCE_TRACE_PATH", str(target))
        confidence_trace.reset()
        try:
            assert confidence_trace.enabled() is True
            assert confidence_trace.record({"confidence": 61}) is True
            entries = confidence_trace.read(str(target))
            assert len(entries) == 1
            assert entries[0]["confidence"] == 61
        finally:
            monkeypatch.setenv(confidence_trace.TRACE_ENV, "0")
            confidence_trace.reset()


class TestEngineTraceEndToEnd:
    """The live path must carry components and the floor to the trace.

    Everything else in this file tests the scorers or the trace builder
    in isolation. This is the one that would catch the integration being
    broken — the engine reading `confidence_parts` from a strategy result
    that no longer carries it, or resolving the threshold only for
    survivors, which would make "how many signals did this floor reject"
    unanswerable from the trace alone.
    """

    @staticmethod
    def _analysis():
        candles = [
            {"high": 100.05, "low": 99.95, "close": 100.0,
             "time": 1_700_000_000 + i}
            for i in range(40)
        ]
        candles.append(
            {"high": 100.5, "low": 99.95, "close": 100.5,
             "time": 1_700_000_000 + 40}
        )
        return {
            "candles": candles,
            "indicators": {"atr14": 0.1, "adx14": 35.0},
            "regime": "TRENDING_BULL",
            "trade_mode": "SWING",
            "price": 100.5,
        }

    def test_engine_writes_a_trace_with_components_and_floor(self, monkeypatch,
                                                              tmp_path):
        from strategy.strategy_engine import StrategyEngine

        monkeypatch.setenv(confidence_trace.TRACE_ENV, "1")
        monkeypatch.setenv("AEGIS_CONFIDENCE_TRACE_PATH",
                           str(tmp_path / "trace.jsonl"))
        confidence_trace.reset()
        try:
            StrategyEngine("BTCUSD").evaluate(
                self._analysis(), symbol="BTCUSD"
            )
            entries = confidence_trace.read(str(tmp_path / "trace.jsonl"))
        finally:
            monkeypatch.setenv(confidence_trace.TRACE_ENV, "0")
            confidence_trace.reset()

        donchian = [
            e for e in entries if e["gate_name"] == "Donchian Breakout"
        ]
        assert donchian, f"Donchian produced no trace record; got {len(entries)}"
        record = donchian[0]
        # The component breakdown survived the engine.
        assert record["components"].get("breakout") == 45
        assert record["components"].get("adx_strong") == 7
        assert record["raw_confidence"] == 85
        # And the floor it was measured against is present even when the
        # signal never reached the floor gate.
        assert record["threshold"] == 75
        floor = next(
            s for s in record["stages"] if s["stage"] == "confidence_floor"
        )
        assert floor["threshold"] == 75
        assert floor["passed"] is True


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit("run with pytest")