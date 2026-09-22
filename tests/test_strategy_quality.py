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


def test_fvg_rejects_chase_when_price_past_zone():
    """Round forensics (PF 0.65/0.29, WR 9-19%): the strategy traded
    the DETECTION, not the LEVEL — entries fired while price was far
    past the gap. A BUY gap whose upper edge (100) sits below the
    current price (101) is extended; decline until the retrace."""
    result = FVGStrategy().evaluate({
        "regime": "RANGING",
        "price": 101.0,
        "fvg": {
            "valid": True,
            "direction": "BUY",
            "upper": 100.0,
            "lower": 99.0,
            "filled": False,
            "quality": "HIGH",
            "score": 60,
        },
    })
    assert result["valid"] is False
    assert "retrace" in result["reason"].lower()


def test_fvg_fires_on_retrace_into_zone():
    # Same gap, price back at the defended edge (99.8 <= upper 100):
    # the zone entry the strategy exists for.
    result = FVGStrategy().evaluate({
        "regime": "RANGING",
        "price": 99.8,
        "fvg": {
            "valid": True,
            "direction": "BUY",
            "upper": 100.0,
            "lower": 99.0,
            "filled": False,
            "quality": "HIGH",
            "score": 60,
        },
    })
    assert result["valid"] is True
    assert result["side"] == "BUY"
    assert result["structural_sl"] < 99.8 < result["structural_tp"]


def test_fvg_sell_mirror_waits_for_upper_retrace():
    # SELL gap defended edge is the lower bound (101): price below it
    # has sprinted away — decline. Price back at/above it — fire.
    fvg = {
        "valid": True,
        "direction": "SELL",
        "upper": 102.0,
        "lower": 101.0,
        "filled": False,
        "quality": "HIGH",
        "score": 60,
    }
    extended = FVGStrategy().evaluate({
        "regime": "RANGING", "price": 100.5, "fvg": dict(fvg),
    })
    assert extended["valid"] is False
    assert "retrace" in extended["reason"].lower()

    retraced = FVGStrategy().evaluate({
        "regime": "RANGING", "price": 101.2, "fvg": dict(fvg),
    })
    assert retraced["valid"] is True
    assert retraced["side"] == "SELL"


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
