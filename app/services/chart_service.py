"""
Chart Service
"""

from app.services.market_service import MarketService
from app.services.symbol_service import symbol_service


class ChartService:

    def __init__(self):

        self.market = MarketService()
        self.symbol = symbol_service

    def candles(

        self,

        symbol=None,

        resolution="1m",

        limit=200,

    ):

        if symbol is None:

            symbol = self.symbol.current()

        return self.market.latest_candles(

            symbol=symbol,

            resolution=resolution,

            minutes=limit,

        )
