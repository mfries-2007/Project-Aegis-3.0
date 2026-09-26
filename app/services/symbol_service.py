from config.constants import DEFAULT_SYMBOLS


class SymbolService:

    def __init__(self):
        self._symbol = "BTCUSD"

    def current(self):
        return self._symbol

    def set(self, symbol):
        self._symbol = symbol.upper()
        print("[SYMBOL] Active Symbol ->", self._symbol)

    def available(self):
        return list(DEFAULT_SYMBOLS)


# Global singleton
symbol_service = SymbolService()