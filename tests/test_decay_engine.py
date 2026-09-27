"""Engine integration: the decay layer dampens, never boosts, never blocks."""
import pytest

import decision.decay_gate as gate
from strategy.strategy_engine import StrategyEngine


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
        ]
        * 45,
    }


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch, tmp_path):
    gate._reset_cache()
    # No decay report on disk: the real layer fails open to 1.0.
    monkeypatch.setattr(gate, "DECAY_REPORT_PATH", tmp_path / "none.json")
    # Isolate dampening behavior from configured thresholds.
    monkeypatch.setattr(
        "strategy.strategy_engine.get_min_confidence", lambda *a, **k: 0
    )
    yield
    gate._reset_cache()


def _candidates(result):
    return {
        c["strategy"]: c for c in result["strategies"] if c.get("valid")
    }


def test_default_noop_records_decay_multiplier():
    result = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    valids = _candidates(result)
    assert valids, "fixture must produce a candidate"
    for candidate in valids.values():
        assert candidate["decay_multiplier"] == 1.0
        assert "DECAY" not in candidate["reason"]


def test_decay_layer_dampens_fading_cell(monkeypatch, tmp_path):
    # MIN_CELL_TRADES is 12 (6a68ca4): the fixture must clear the floor
    # for a FADING verdict to be reachable at all.
    # 2026-09-27: BTC trades per-symbol classes ("BTC VWAP Reversion")
    # whose gate lookups translate to the shared "VWAP Reversion" cell —
    # the decay report's shared-name key still dampens the class.
    fading = [{"pnl": 2.0, "closed_at": f"2026-08-{d:02d}"} for d in range(1, 16)]
    fading += [{"pnl": -2.0, "closed_at": f"2026-09-{d:02d}"} for d in range(1, 8)]
    from learning.decay_monitor import check_records, save_decay_report

    report = check_records(
        [
            {**r, "strategy": "VWAP Reversion", "regime": "RANGING", "symbol": "BTCUSD"}
            for r in fading
        ]
    )
    # Baseline first: no decay report (the autouse fixture's none.json).
    baseline = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    base = _candidates(baseline)
    assert base, "baseline must produce candidates"

    # Then the same run with the fading report active:
    # VWAP Reversion in RANGING is FADING.
    path = tmp_path / "decay.json"
    save_decay_report(report, path=path)
    with monkeypatch.context() as m:
        m.setattr(gate, "DECAY_REPORT_PATH", path)
        gate._reset_cache()
        dampened = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    damped = _candidates(dampened)
    assert "BTC VWAP Reversion" in damped
    assert damped["BTC VWAP Reversion"]["decay_multiplier"] == 0.85
    assert "DECAY x0.85" in damped["BTC VWAP Reversion"]["reason"]
    assert (
        damped["BTC VWAP Reversion"]["confidence"]
        < base["BTC VWAP Reversion"]["confidence"]
    )
    # The halving guardrail holds even with decay stacked on the others.
    assert (
        damped["BTC VWAP Reversion"]["confidence"]
        >= damped["BTC VWAP Reversion"]["pre_learning_confidence"] // 2
    )


def test_decay_layer_never_boosts_or_blocks(monkeypatch, tmp_path):
    # STABLE cell -> 1.0, candidate still valid, no reason tag.
    stable = [
        {"pnl": 2.0, "closed_at": f"2026-08-{d:02d}"}
        for d in range(1, 11)
    ] + [
        {"pnl": 1.8, "closed_at": f"2026-09-{d:02d}"} for d in range(1, 8)
    ]
    from learning.decay_monitor import check_records, save_decay_report

    report = check_records(
        [
            {**r, "strategy": "VWAP Reversion", "regime": "RANGING"}
            for r in stable
        ]
    )
    path = tmp_path / "decay.json"
    save_decay_report(report, path=path)
    monkeypatch.setattr(gate, "DECAY_REPORT_PATH", path)
    gate._reset_cache()

    result = StrategyEngine("BTCUSD").evaluate(_vwap_analysis())
    valids = _candidates(result)
    assert "BTC VWAP Reversion" in valids
    assert valids["BTC VWAP Reversion"]["decay_multiplier"] == 1.0


def test_apply_dampen_helper_is_the_single_owner():
    """The extracted helper clamps, rescales, and tags — used by all layers."""
    from strategy.strategy_engine import StrategyEngine

    normalized = {"confidence": 80, "reason": "base"}
    StrategyEngine._apply_dampen(normalized, "decay", 0.5, "DECAY x0.50")
    assert normalized["confidence"] == 40
    assert normalized["decay_multiplier"] == 0.5
    assert normalized["reason"] == "base | DECAY x0.50"

    # 1.0 records the audit field without touching anything else.
    StrategyEngine._apply_dampen(normalized, "ml", 1.0, "ignored")
    assert normalized["ml_multiplier"] == 1.0
    assert normalized["confidence"] == 40
    assert normalized["reason"] == "base | DECAY x0.50"
