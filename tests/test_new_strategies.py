"""
Tests for VWAP Reversion (ranging fade to VWAP).

(ATR Squeeze tests were removed with the strategy's 2026-09-20
retirement — see decision/strategy_gates.py and Decisions.md.)
"""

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


