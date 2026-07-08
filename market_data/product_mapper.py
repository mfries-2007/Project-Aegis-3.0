"""
Product Mapper

Converts symbols into Delta product IDs.
"""

from exchange.market import MarketService


class ProductMapper:

    def __init__(self):

        self.market = MarketService()

        self._cache = {}

        self.refresh()

    def refresh(self):

        products = self.market.products()

        self._cache.clear()

        for product in products:

            self._cache[product["symbol"]] = product["id"]

    def product_id(self, symbol: str):

        return self._cache.get(symbol)

    def product(self, symbol: str):

        pid = self.product_id(symbol)

        if pid is None:
            return None

        return self.market.product(pid)