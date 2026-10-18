class Asset:

    def __init__(self, symbol):

        self.symbol = symbol.upper()

    @property
    def is_btc(self):
        return self.symbol == "BTC"

    @property
    def is_eth(self):
        return self.symbol == "ETH"
