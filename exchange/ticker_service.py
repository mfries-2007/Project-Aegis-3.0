"""
Live Ticker Service
"""

from exchange.market import MarketService


class TickerService:

    def __init__(self):

        self.market = MarketService()

    def price(self, symbol):

        ticker = self.market.ticker(symbol)

        if not ticker:
            return None

        for key in (
            "close",
            "mark_price",
            "spot_price",
            "last_price",
            "price",
        ):

            if key in ticker:

                try:
                    return float(ticker[key])
                except Exception:
                    pass

        return None