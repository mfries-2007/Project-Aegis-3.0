"""
Ticker Service
"""

from exchange.market import MarketService


class TickerService:

    def __init__(self):

        self.market = MarketService()

    def ticker(
        self,
        symbol: str,
    ):

        return self.market.ticker(symbol)