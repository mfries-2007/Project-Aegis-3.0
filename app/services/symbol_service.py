class SymbolService:

    def __init__(self):
        self._symbol = "BTCUSD"

    def current(self):
        return self._symbol

    def set(self, symbol):
        self._symbol = symbol.upper()
        print("[SYMBOL] Active Symbol ->", self._symbol)

    def available(self):
        return [
            "BTCUSD",
            "ETHUSD",
        ]


# Global singleton
symbol_service = SymbolService()