"""Regime evidence multiplier: cell gating, dampen-only, engine wiring."""
import json

import pytest

import decision.regime_evidence as regime_evidence
from decision.regime_evidence import (
    MIN_CELL_TRADES,
    MULT_ABSENT,
    MULT_BORDERLINE,
    evaluate,
)


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(
        regime_evidence, "EVIDENCE_PATH", tmp_path / "evidence.json"
    )
    regime_evidence._reset_cache()
    yield
    regime_evidence._reset_cache()


def _write_table(groups):
    regime_evidence.EVIDENCE_PATH.write_text(
        json.dumps({"groups": groups}), encoding="utf-8"
    )
    regime_evidence._reset_cache()


def test_no_file_is_a_noop():
    assert evaluate("FVG", "RANGING", "BTCUSD") == (1.0, "no evidence table")


def test_missing_cell_is_a_noop():
    _write_table({"FVG|RANGING|BTCUSD": {"trades": 50}})
    assert evaluate("FVG", "TRENDING_BULL", "BTCUSD")[0] == 1.0


def test_small_cell_earns_no_multiplier():
    _write_table(
        {"FVG|RANGING|BTCUSD": {"trades": MIN_CELL_TRADES - 1, "expectancy": -1.0}}
    )
    multiplier, reason = evaluate("FVG", "RANGING", "BTCUSD")
    assert multiplier == 1.0
    assert "sample" in reason


def test_positive_cell_is_never_penalized():
    _write_table(
        {"FVG|RANGING|BTCUSD": {"trades": 60, "expectancy": 0.5, "profit_factor": 1.4}}
    )
    assert evaluate("FVG", "RANGING", "BTCUSD") == (1.0, "cell expectancy positive")


def test_negative_cell_dampens_borderline():
    _write_table(
        {"FVG|RANGING|BTCUSD": {"trades": 60, "expectancy": -0.1,
                         "profit_factor": 0.8}}
    )
    multiplier, reason = evaluate("FVG", "RANGING", "BTCUSD")
    assert multiplier == MULT_BORDERLINE
    assert "n=60" in reason


def test_negative_cell_with_broken_pf_dampens_harder():
    _write_table(
        {"FVG|RANGING|BTCUSD": {"trades": 60, "expectancy": -0.1,
                         "profit_factor": 0.3}}
    )
    assert evaluate("FVG", "RANGING", "BTCUSD")[0] == MULT_ABSENT


def test_engine_records_and_applies_evidence_multiplier(monkeypatch):
    import strategy.strategy_engine as se
    from strategy.strategy_engine import StrategyEngine

    monkeypatch.setattr(se, "get_min_confidence", lambda *a, **k: 0)
    analysis = {
        "regime": "RANGING",
        "trend": "SIDEWAYS",
        "momentum": "NEUTRAL",
        "strength": "WEAK",
        "volatility": "LOW",
        "price": 103.0,
        "indicators": {"vwap": 100.0, "atr14": 1.0, "rsi14": 72.0},
        "candles": [
            {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
        ] * 45,
    }
    # A real (empty) evidence table: multiplier recorded as 1.0.
    result = StrategyEngine("BTCUSD").evaluate(analysis)
    valids = [s for s in result["strategies"] if s.get("valid")]
    assert valids
    for candidate in valids:
        assert candidate["evidence_multiplier"] == 1.0


def test_engine_learning_floor_holds_under_combined_dampening(monkeypatch):
    import strategy.strategy_engine as se
    from strategy.strategy_engine import StrategyEngine

    monkeypatch.setattr(se, "get_min_confidence", lambda *a, **k: 0)
    monkeypatch.setattr(
        "decision.confidence_ai.evaluate_confidence",
        lambda analysis: 0.75,  # ML worst case
    )
    # RANGING shape: the engine's current entry conditions produce a
    # valid candidate here (VWAP Reversion), unlike the stale
    # TRENDING_BULL fixture whose synthetic ADX no longer reaches the
    # trend strategies.
    analysis = {
        "regime": "RANGING",
        "trend": "SIDEWAYS",
        "momentum": "NEUTRAL",
        "strength": "WEAK",
        "volatility": "LOW",
        "price": 103.0,
        "indicators": {"vwap": 100.0, "atr14": 1.0, "rsi14": 72.0},
        "candles": [
            {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
        ] * 45,
    }
    result = StrategyEngine("BTCUSD").evaluate(analysis)
    valids = [s for s in result["strategies"] if s.get("valid")]
    assert valids
    for candidate in valids:
        pre = candidate["pre_learning_confidence"]
        floor = int(round(pre * 0.5))
        assert candidate["confidence"] >= floor


def test_worst_case_combined_still_at_least_half():
    # Pure math: ML 0.75 * EV 0.85 = 0.6375 -> floored to 0.5 of pre.
    assert 0.75 * MULT_ABSENT > 0.5


def test_pre_learning_confidence_recorded(monkeypatch):
    import strategy.strategy_engine as se
    from strategy.strategy_engine import StrategyEngine

    monkeypatch.setattr(se, "get_min_confidence", lambda *a, **k: 0)
    # RANGING shape: the engine's current entry conditions produce a
    # valid candidate here (VWAP Reversion), unlike the stale
    # TRENDING_BULL fixture whose synthetic ADX no longer reaches the
    # trend strategies.
    analysis = {
        "regime": "RANGING",
        "trend": "SIDEWAYS",
        "momentum": "NEUTRAL",
        "strength": "WEAK",
        "volatility": "LOW",
        "price": 103.0,
        "indicators": {"vwap": 100.0, "atr14": 1.0, "rsi14": 72.0},
        "candles": [
            {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
        ] * 45,
    }
    result = StrategyEngine("BTCUSD").evaluate(analysis)
    valids = [s for s in result["strategies"] if s.get("valid")]
    assert valids
    for candidate in valids:
        assert candidate["pre_learning_confidence"] >= candidate["confidence"]
