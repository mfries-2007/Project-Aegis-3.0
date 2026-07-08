import time

from indicators.indicator_engine import IndicatorEngine
from market_data.candle_service import CandleService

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

for key, value in result.items():

    print("=" * 50)

    print(key)

    print(value)