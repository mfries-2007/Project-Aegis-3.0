from strategy.breakout import BreakoutStrategy
from strategy.fvg import FVGStrategy
from strategy.pullback import PullbackStrategy
from strategy.range import RangeStrategy
from strategy.strategy_engine import StrategyEngine


def test_breakout_rejects_directional_regime_conflict():
    result = BreakoutStrategy().evaluate({
        "regime": "TRENDING_BEAR",
        "breakout": {"detected": True, "side": "BUY"},
    })
    assert result["valid"] is False
    assert "conflicts" in result["reason"]


def test_fvg_rejects_directional_regime_conflict():
    result = FVGStrategy().evaluate({
        "regime": "TRENDING_BULL",
        "fvg": {"valid": True, "direction": "SELL"},
    })
    assert result["valid"] is False
    assert "conflicts" in result["reason"]


def test_strategy_engine_exposes_regime_alignment():
    result = StrategyEngine().evaluate({
        "regime": "TRENDING_BULL",
        "trend": "BULLISH",
        "momentum": "BULLISH",
        "strength": "STRONG",
    })
    assert all("regime_aligned" in item for item in result["strategies"])


def test_breakout_rejects_unconfirmed_level_crossing():
    result = BreakoutStrategy().evaluate({
        "regime": "TRENDING_BULL",
        "breakout": {"detected": True, "side": "BUY"},
    })
    assert result["valid"] is False
    assert "confirmation" in result["reason"]


def test_pullback_rejects_incomplete_indicators():
    result = PullbackStrategy().evaluate({
        "regime": "TRENDING_BULL",
        "trend": "BULLISH",
        "momentum": "BULLISH",
        "indicators": {"rsi14": 48, "ema20": 105},
    })
    assert result["valid"] is False
    assert "indicators" in result["reason"].lower()


def test_range_reaction_improves_entry_quality():
    range_data = {
        "detected": True,
        "support": 100,
        "resistance": 110,
        "position": "LOW",
        "confirmed": True,
        "reaction": False,
        "boundary_strength": 80,
    }
    no_reaction = RangeStrategy().evaluate({
        "regime": "RANGING",
        "range": range_data,
    })
    with_reaction = RangeStrategy().evaluate({
        "regime": "RANGING",
        "range": dict(range_data, reaction=True),
    })
    assert no_reaction["valid"] is True
    assert with_reaction["valid"] is True
    assert with_reaction["confidence"] > no_reaction["confidence"]
