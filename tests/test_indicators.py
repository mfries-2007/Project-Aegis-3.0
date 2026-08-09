from indicators.indicator_engine import IndicatorEngine


def test_indicator_engine_returns_all_expected_metrics_for_short_history():
    candles = [
        {"close": 100.0 + index, "high": 101.0 + index,
         "low": 99.0 + index, "volume": 10.0}
        for index in range(5)
    ]

    result = IndicatorEngine().calculate(candles)

    assert set(result) == {
        "sma20", "sma200", "ema20", "ema50", "rsi14", "macd",
        "atr14", "adx14", "bollinger", "vwap", "momentum",
    }
