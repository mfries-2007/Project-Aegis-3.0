from market_intelligence.intelligence_engine import IntelligenceEngine


def test_intelligence_analysis_keeps_the_input_indicators():
    indicators = {
        "ema20": 110.0, "ema50": 100.0, "sma20": 105.0,
        "rsi14": 55.0,
        "macd": {"macd": 2.0, "signal": 1.0, "histogram": 1.0},
        "adx14": 30.0, "atr14": 2.0, "bollinger": None,
        "momentum": 1.0,
    }

    result = IntelligenceEngine().analyze(indicators)

    assert result["indicators"] is indicators
    assert result["recommendation"] in {
        "STRONG BUY", "BUY", "WAIT", "SELL", "STRONG SELL",
    }
