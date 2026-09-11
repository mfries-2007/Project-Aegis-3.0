from strategy.breakout import BreakoutStrategy
from strategy.fvg import FVGStrategy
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
