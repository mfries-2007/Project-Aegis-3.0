"""
Market Service
"""

from exchange.rest_client import RestClient


class MarketService:

    def __init__(self):

        self.client = RestClient()

    def ticker(self, symbol: str):

        return self.client.get(
            "/v2/tickers",
            params={
                "symbol": symbol
            }
        )