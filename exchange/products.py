"""
Product Utilities
"""

from __future__ import annotations

from exchange.market import MarketService


class ProductService:

    def __init__(self):

        self.market = MarketService()

    def all(self):

        return self.market.products()

    def find(self, symbol: str):

        products = self.market.products()

        for product in products:

            if product.get("symbol") == symbol:
                return product

        return None