import time

from indicators.indicator_engine import IndicatorEngine
from market_data.candle_service import CandleService
from market_intelligence.intelligence_engine import IntelligenceEngine

service = CandleService()

now = int(time.time())

candles = service.history(
    "BTCUSDT",
    "1m",
    now - 7200,
    now,
)

indicators = IndicatorEngine().calculate(candles)

analysis = IntelligenceEngine().analyze(indicators)

print(analysis)