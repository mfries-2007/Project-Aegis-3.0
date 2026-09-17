from backtesting.independent_strategy_research import IndependentStrategyResearch


def candles():
    return [
        {"time": 1, "open": 100, "high": 101, "low": 99, "close": 100},
        {"time": 2, "open": 100, "high": 111, "low": 100, "close": 103},
        {"time": 3, "open": 103, "high": 103, "low": 98, "close": 99},
    ]


def snapshot():
    return {
        "time": 1,
        "decision": {
            "entry": 100,
            "stop_loss": 95,
            "strategies": [{
                "valid": True,
                "strategy": "Trend Following",
                "side": "BUY",
                "confidence": 80,
                "reason": "trend",
            }],
        },
    }


def test_independent_research_walks_forward_and_records_win():
    result = IndependentStrategyResearch(fee_per_lot=0).evaluate(
        [snapshot()], candles(), "BTCUSD", "SCALP"
    )
    observation = result["observations"][0]
    assert observation["outcome"] == "WIN"
    assert observation["exit"] == 110
    assert result["strategies"]["Trend Following"]["wins"] == 1


def test_same_candle_sl_is_conservative():
    data = candles()
    data[1]["low"] = 94
    result = IndependentStrategyResearch(fee_per_lot=0).evaluate(
        [snapshot()], data, "BTCUSD", "SCALP"
    )
    assert result["observations"][0]["outcome"] == "LOSS"
