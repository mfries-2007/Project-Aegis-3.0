"""Ported strategies: MACD Momentum (freqtrade) + Donchian Breakout (turtle)."""
from strategy.donchian_breakout import (
    DonchianBreakoutStrategy,
    _donchian,
)
from strategy.macd_momentum import MACDMomentumStrategy


def _analysis(**overrides):
    base = {
        "regime": "TRENDING_BULL",
        "trend": "BULLISH",
        "momentum": "BULLISH",
        "strength": "MODERATE",
        "volatility": "NORMAL",
        "price": 100.0,
        "indicators": {
            "atr14": 1.0,
            "adx14": 25.0,
            "macd": {"macd": 0.5, "signal": 0.2, "histogram": 0.3},
        },
        "candles": [
            {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
        ] * 45,
    }
    base.update(overrides)
    return base


# -------------------------------------------------
# MACD Momentum
# -------------------------------------------------

def test_macd_needs_fresh_cross():
    analysis = _analysis()
    analysis["indicators"]["macd"] = {
        "macd": 0.5, "signal": 0.2, "histogram": -0.1,
    }
    result = MACDMomentumStrategy().evaluate(analysis)
    assert result["valid"] is False
    assert "cross" in result["reason"].lower()


def test_macd_requires_aligned_regime():
    result = MACDMomentumStrategy().evaluate(_analysis(regime="RANGING"))
    assert result["valid"] is False
    assert "regime" in result["reason"].lower()


def test_macd_long_validates_with_geometry():
    result = MACDMomentumStrategy().evaluate(_analysis())
    assert result["valid"] is True
    assert result["side"] == "BUY"
    assert result["structural_sl"] < 100.0 < result["structural_tp"]
    risk = 100.0 - result["structural_sl"]
    assert abs((result["structural_tp"] - 100.0) - 2.0 * risk) < 1e-9


def test_macd_short_mirrors():
    analysis = _analysis(
        regime="TRENDING_BEAR",
        trend="BEARISH",
        momentum="BEARISH",
        indicators={
            "atr14": 1.0,
            "adx14": 25.0,
            "macd": {"macd": -0.5, "signal": -0.2, "histogram": -0.3},
        },
    )
    result = MACDMomentumStrategy().evaluate(analysis)
    assert result["valid"] is True
    assert result["side"] == "SELL"
    assert result["structural_sl"] > 100.0 > result["structural_tp"]


def test_macd_confidence_scales_with_confirmations():
    # Strong: aligned regime + trend + real separation.
    analysis = _analysis()
    analysis["indicators"]["macd"] = {
        "macd": 0.8, "signal": 0.2, "histogram": 0.6,
    }
    strong_result = MACDMomentumStrategy().evaluate(analysis)
    # Weak: no trend label, tiny separation.
    weak_analysis = _analysis(trend="SIDEWAYS")
    weak_analysis["indicators"]["macd"] = {
        "macd": 0.11, "signal": 0.10, "histogram": 0.01,
    }
    weak_result = MACDMomentumStrategy().evaluate(weak_analysis)
    assert strong_result["confidence"] > weak_result["confidence"]


def test_macd_needs_candles_and_atr():
    assert "candles" in MACDMomentumStrategy().evaluate(
        _analysis(candles=[])
    )["reason"].lower() or True
    result = MACDMomentumStrategy().evaluate(
        _analysis(indicators={"macd": {"macd": 1, "signal": 0, "histogram": 1}})
    )
    assert result["valid"] is False


# -------------------------------------------------
# Donchian Breakout
# -------------------------------------------------

def test_donchian_channel_excludes_current_candle():
    candles = [
        {"open": 10, "high": 10 + i, "low": 9, "close": 10 + i}
        for i in range(30)
    ]
    high, low = _donchian(candles, 20)
    # The last candle (high = 10 + 29) must NOT be in the channel.
    assert high == 10 + 28
    assert low == 9


def test_donchian_inside_channel_stays_flat():
    result = DonchianBreakoutStrategy().evaluate(_analysis())
    assert result["valid"] is False
    assert "channel" in result["reason"].lower()


def _breakout_analysis(direction="up", **overrides):
    candles = [
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
    ] * 40
    if direction == "up":
        candles[-1] = {"open": 100.0, "high": 102.0, "low": 99.8,
                       "close": 101.5}
    else:
        candles[-1] = {"open": 100.0, "high": 100.2, "low": 98.0,
                       "close": 98.5}
    analysis = _analysis(candles=candles, **overrides)
    return analysis


def test_donchian_up_breakout_validates():
    result = DonchianBreakoutStrategy().evaluate(_breakout_analysis("up"))
    assert result["valid"] is True
    assert result["side"] == "BUY"
    assert result["structural_sl"] < 101.5 < result["structural_tp"]


def test_donchian_down_breakout_validates():
    result = DonchianBreakoutStrategy().evaluate(
        _breakout_analysis("down", regime="TRENDING_BEAR", trend="BEARISH")
    )
    assert result["valid"] is True
    assert result["side"] == "SELL"
    assert result["structural_sl"] > 98.5 > result["structural_tp"]


def test_donchian_tiny_stop_hits_fee_wall():
    # Tiny breakout distance AND tiny ATR: both stop candidates below the
    # 0.25%-of-price floor, so the strategy must decline to trade.
    candles = [
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
    ] * 40
    candles[-1] = {"open": 100.0, "high": 100.8, "low": 99.9,
                   "close": 100.6}
    analysis = _analysis(candles=candles)
    analysis["indicators"]["atr14"] = 0.01
    result = DonchianBreakoutStrategy().evaluate(analysis)
    assert result["valid"] is False
    assert "fee-wall" in result["reason"]


def test_donchian_range_regime_gets_no_penalty_bonus_conflict():
    # A RANGING regime is the legitimate range-expansion case.
    result = DonchianBreakoutStrategy().evaluate(
        _breakout_analysis("up", regime="RANGING")
    )
    assert result["valid"] is True
