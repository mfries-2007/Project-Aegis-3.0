import time

from decision.decision_engine import DecisionEngine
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

analysis = IntelligenceEngine().analyze(
    IndicatorEngine().calculate(candles)
)

price = candles[-1]["close"]

decision = DecisionEngine().decide(
    analysis,
    price,
    1000,
)

print(decision)