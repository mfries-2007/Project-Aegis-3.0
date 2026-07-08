from market_data.candle_service import CandleService

from indicators.indicator_engine import IndicatorEngine

import time

service = CandleService()

now = int(time.time())

candles = service.history(
    "BTCUSDT",
    "1m",
    now - 7200,
    now,
)

engine = IndicatorEngine()

result = engine.calculate(candles)

print()

for key, value in result.items():

    print(key)

    print(value)

    print()