"""
Market Service
"""

from exchange.client import ExchangeClient

from exchange.endpoints import (
    PRODUCTS,
    TICKER,
    CANDLES,
)

class MarketService:

    def __init__(self):

        self.client = ExchangeClient()

    def products(self):

        return self.client.public_get(
            PRODUCTS,
        ).get("result", [])

    def ticker(self, symbol):

        data = self.client.public_get(
            TICKER,
            params={
                "symbol": symbol,
            },
        ).get("result", {})

        if isinstance(data, list):

            for product in data:

                if product.get("symbol") == symbol:

                    return product

            return {}

        return data

    def candles(self, symbol, resolution, start, end):

        return self.client.public_get(
            CANDLES,
            params={
                "symbol": symbol,
                "resolution": resolution,
                "start": start,
                "end": end,
            },
        ).get("result", [])

    def orderbook(self, product_id):

        return self.client.public_get(
            f"/v2/l2orderbook/{product_id}",
        ).get("result", {})