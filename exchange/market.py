"""
Market Data Wrapper
"""

from __future__ import annotations

from exchange.client import DeltaClient


class MarketService:

    def __init__(self):

        self.client = DeltaClient().sdk()

    def products(self):

        return self.client.get_products()

    def product(self, product_id: int):

        return self.client.get_product(product_id)

    def ticker(self, symbol: str):

        return self.client.get_ticker(symbol)

    def orderbook(self, product_id: int):

        return self.client.get_l2_orderbook(product_id)