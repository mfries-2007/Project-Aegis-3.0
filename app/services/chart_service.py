"""
Chart Service
"""

from app.services.market_service import MarketService
from app.services.symbol_service import symbol_service


class ChartService:

    def __init__(self):

        self.market = MarketService()

    def candles(
        self,
        symbol=None,
        resolution="1m",
        limit=200,
    ):

        return self.market.latest_candles(
            symbol=symbol or symbol_service.current(),
            resolution=resolution,
            minutes=limit,
        )
