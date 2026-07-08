"""
Market Watchlist
"""


class Watchlist:

    def __init__(self):

        self.symbols = [
            "BTCUSDT",
            "ETHUSDT",
        ]

    def all(self):

        return list(self.symbols)

    def add(self, symbol: str):

        if symbol not in self.symbols:

            self.symbols.append(symbol)

    def remove(self, symbol: str):

        if symbol in self.symbols:

            self.symbols.remove(symbol)