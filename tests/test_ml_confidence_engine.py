"""Engine integration: the ML layer must dampen, never boost, never block."""
import pytest

import decision.confidence_ai as confidence_ai
import strategy.strategy_engine as se
from strategy.strategy_engine import StrategyEngine


@pytest.fixture(autouse=True)
def _clean_cache():
    confidence_ai._reset_cache()
    yield
    confidence_ai._reset_cache()


def _vwap_analysis():
    """A payload where VWAP Reversion legitimately fires (SELL)."""
    return {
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


@pytest.fixture(autouse=True)
def _lower_gates(monkeypatch):
    # Isolate the ML behavior from the configured thresholds.
    monkeypatch.setattr(se, "get_min_confidence", lambda *a, **k: 0)


def _valid_candidates(result):
    return [s for s in result["strategies"] if s.get("valid")]


def test_default_state_records_noop_multiplier():
    # Real machine state: no shipped artefact -> multiplier 1.0.
    result = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    valids = _valid_candidates(result)
    assert valids, "fixture must produce a candidate"
    for candidate in valids:
        assert candidate["ml_multiplier"] == 1.0


def test_ml_multiplier_dampens_confidence(monkeypatch):
    # Baseline with the real (unpatched, no-artifact) ML layer...
    baseline = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    base = {c["strategy"]: c for c in _valid_candidates(baseline)}
    assert base, "baseline must produce candidates"
    # ...then the same run with a dampening ML layer active.
    with monkeypatch.context() as m:
        m.setattr(
            confidence_ai, "evaluate_confidence", lambda analysis: 0.5
        )
        dampened = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    damped = {c["strategy"]: c for c in _valid_candidates(dampened)}
    for name, candidate in damped.items():
        assert candidate["ml_multiplier"] == 0.5
        assert candidate["confidence"] < base[name]["confidence"]
        assert "ML x0.50" in candidate["reason"]


def test_ml_never_creates_candidates(monkeypatch):
    # A 0.5 multiplier must not resurrect a candidate the gates killed.
    monkeypatch.setattr(se, "get_min_confidence", lambda *a, **k: 95)
    monkeypatch.setattr(
        confidence_ai, "evaluate_confidence", lambda analysis: 0.5
    )
    analysis = _vwap_analysis()
    analysis["indicators"]["rsi14"] = 55.0  # VWAP reversion will not fire
    result = StrategyEngine("BTCUSD").evaluate(analysis)
    assert not _valid_candidates(result)


def test_ml_failure_never_breaks_the_engine(monkeypatch):
    def boom(analysis):
        raise RuntimeError("ml exploded")

    monkeypatch.setattr(confidence_ai, "evaluate_confidence", boom)
    result = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    valids = _valid_candidates(result)
    assert valids, "candidates must survive an ML failure"
    for candidate in valids:
        assert candidate["ml_multiplier"] == 1.0
