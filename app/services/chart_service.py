"""
Chart Service
"""

from app.services.market_service import MarketService


class ChartService:

    def __init__(self):

        self.market = MarketService()

    def candles(
        self,
        symbol="BTCUSDT",
        resolution="1m",
        limit=200,
    ):

        return self.market.latest_candles(
            symbol=symbol,
            resolution=resolution,
            minutes=limit,
        )