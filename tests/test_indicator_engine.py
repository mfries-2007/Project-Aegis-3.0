from indicators.ema import ema


def test_ema_returns_none_without_enough_candles():
    assert ema([{"close": 100.0}], 2) is None
