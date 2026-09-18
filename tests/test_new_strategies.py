"""
Tests for the new strategies: VWAP Reversion (ranging fade to VWAP)
and ATR Squeeze (compression-release band breakout).
"""

from strategy.atrsqueeze import ATRSqueezeStrategy
from strategy.vwap_reversion import VWAPReversionStrategy


def base_analysis(regime="RANGING"):
    return {
        "regime": regime,
        "trend": "SIDEWAYS",
        "momentum": "NEUTRAL",
        "strength": "WEAK",
        "volatility": "LOW",
        "price": 100.0,
        "indicators": {
            "vwap": 100.0,
            "atr14": 1.0,
            "rsi14": 50.0,
        },
        "candles": [
            {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
        ] * 45,
    }


# -------------------------------------------------
# VWAP Reversion
# -------------------------------------------------

def test_vwap_reversion_needs_ranging():
    result = VWAPReversionStrategy().evaluate(
        base_analysis(regime="TRENDING_BULL")
    )
    assert result["valid"] is False
    assert "ranging" in result["reason"].lower()


def test_vwap_reversion_skips_small_stretch():
    result = VWAPReversionStrategy().evaluate(base_analysis())
    assert result["valid"] is False
    assert "stretch" in result["reason"].lower()


def test_vwap_reversion_fades_stretched_market():
    analysis = base_analysis()
    analysis["price"] = 103.0          # 3 ATR above VWAP
    analysis["indicators"]["rsi14"] = 72.0
    result = VWAPReversionStrategy().evaluate(analysis)
    assert result["valid"] is True
    assert result["side"] == "SELL"
    assert result["confidence"] >= 60
    # SL above entry, TP below.
    assert result["structural_sl"] > 103.0
    assert result["structural_tp"] < 103.0


def test_vwap_reversion_needs_rsi_confirmation():
    analysis = base_analysis()
    analysis["price"] = 103.0          # stretched but RSI neutral
    result = VWAPReversionStrategy().evaluate(analysis)
    assert result["valid"] is False
    assert "RSI" in result["reason"]


def test_vwap_reversion_long_side_below_vwap():
    analysis = base_analysis()
    analysis["price"] = 97.0           # 3 ATR below VWAP
    analysis["indicators"]["rsi14"] = 25.0
    result = VWAPReversionStrategy().evaluate(analysis)
    assert result["valid"] is True
    assert result["side"] == "BUY"


# -------------------------------------------------
# ATR Squeeze
# -------------------------------------------------

def squeeze_analysis(tight=True, breakout="up"):
    """Build candles with either a tight or a wide recent band."""
    candles = []
    price = 100.0
    for i in range(60):
        if tight and i >= 40:
            step = 0.05  # compression window
        elif not tight and i >= 40:
            step = 1.5   # expansion window -> no squeeze
        else:
            step = 0.5 if (i // 10) % 2 == 0 else -0.5
        o = price
        c = price + step
        candles.append(
            {"open": o, "high": max(o, c) + 0.1, "low": min(o, c) - 0.1,
             "close": c}
        )
        price = c
    last = dict(candles[-1])
    if breakout == "up":
        last["close"] = 102.5
        last["high"] = 102.7
    elif breakout == "down":
        last["close"] = 96.5
        last["low"] = 96.3
    candles[-1] = last

    return {
        "regime": "TRANSITION",
        "trend": "NEUTRAL",
        "momentum": "NEUTRAL",
        "price": last["close"],
        "indicators": {"atr14": 1.0},
        "candles": candles,
    }


def test_squeeze_needs_compression_first():
    result = ATRSqueezeStrategy().evaluate(
        squeeze_analysis(tight=False, breakout="none")
    )
    assert result["valid"] is False
    assert "squeeze" in result["reason"].lower()


def test_squeeze_needs_band_break_close():
    result = ATRSqueezeStrategy().evaluate(
        squeeze_analysis(tight=True, breakout="none")
    )
    assert result["valid"] is False
    assert "inside the band" in result["reason"]


def test_squeeze_up_breakout_validates():
    analysis = squeeze_analysis(tight=True, breakout="up")
    analysis["trend"] = "BULLISH"
    analysis["momentum"] = "STRONG_BULLISH"
    result = ATRSqueezeStrategy().evaluate(analysis)
    assert result["valid"] is True
    assert result["side"] == "BUY"
    assert result["confidence"] >= 60
    assert result["structural_sl"] < analysis["price"]


def test_squeeze_down_breakout_validates():
    analysis = squeeze_analysis(tight=True, breakout="down")
    analysis["trend"] = "BEARISH"
    analysis["momentum"] = "STRONG_BEARISH"
    result = ATRSqueezeStrategy().evaluate(analysis)
    assert result["valid"] is True
    assert result["side"] == "SELL"


def test_squeeze_respects_engine_gate(tmp_path, monkeypatch):
    # Raise the floor above what the fixture can score so the gate
    # (not the fixture) decides the outcome.
    monkeypatch.setattr(ATRSqueezeStrategy, "MIN_SCORE", 99)
    analysis = squeeze_analysis(tight=True, breakout="up")
    result = ATRSqueezeStrategy().evaluate(analysis)
    assert result["valid"] is False
    assert "below floor" in result["reason"].lower()
