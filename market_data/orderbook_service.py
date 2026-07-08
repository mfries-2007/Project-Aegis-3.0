"""
Order Book Service
"""

from __future__ import annotations

from exchange.market import MarketService


class OrderBookService:

    def __init__(self):

        self.market = MarketService()

    def by_product_id(self, product_id: int):

        return self.market.orderbook(product_id)

    def by_symbol(self, symbol: str):

        products = self.market.products()

        for product in products:

            if product["symbol"] == symbol:

                return self.market.orderbook(product["id"])

        raise ValueError(f"Unknown symbol: {symbol}")