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

        self._cache.clear()

        products = self.market.products()

        if isinstance(products, dict):
            products = products.get("result", [])

        for product in products:

            symbol = product.get("symbol")
            pid = product.get("id")

            if symbol and pid:
                self._cache[symbol] = pid

    def product_id(self, symbol):

        return self._cache.get(symbol)

    def product(self, symbol):

        pid = self.product_id(symbol)

        if pid is None:
            return None

        return self.market.orderbook(pid)