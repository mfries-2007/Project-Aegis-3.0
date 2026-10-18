"""
Indicator Panel Service
"""

from app.services.market_service import MarketService
from app.services.analysis_service import AnalysisService


class IndicatorPanelService:

    def __init__(self):

        self.market = MarketService()

        self.analysis = AnalysisService()

    def indicators(self):

        candles = self.market.latest_candles()

        if not candles:

            return None

        result = self.analysis.analyze(candles)

        return result["indicators"]
