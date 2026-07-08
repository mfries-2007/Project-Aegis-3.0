"""
Analysis Service
"""

from indicators.indicator_engine import IndicatorEngine
from market_intelligence.intelligence_engine import IntelligenceEngine
from decision.decision_engine import DecisionEngine


class AnalysisService:

    def __init__(self):

        self.indicators = IndicatorEngine()

        self.intelligence = IntelligenceEngine()

        self.decision = DecisionEngine()

    def analyze(
        self,
        candles,
        balance=10000,
    ):

        indicator_data = self.indicators.calculate(
            candles
        )

        intelligence = self.intelligence.analyze(
            indicator_data
        )

        price = candles[-1]["close"]

        decision = self.decision.decide(
            intelligence,
            price,
            balance,
        )

        return {

            "price": price,

            "indicators": indicator_data,

            "analysis": intelligence,

            "decision": decision,

        }