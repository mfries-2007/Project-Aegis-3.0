from config.constants import DEFAULT_SYMBOLS


class SymbolService:

    def __init__(self):
        # 2026-10-10 operator order: focus on XRP only until the
        # funding goal is met. The default ANALYZED symbol opens on
        # XRPUSD so the decision path, chart and panels all watch the
        # one symbol the autopilot is allowed to trade (the scanner's
        # FOCUS_SYMBOLS gate in always_on_scanner.py enforces the same
        # focus on the rotation side). Any symbol can still be selected
        # from the toolbar — the focus is a default, not a lockout.
        self._symbol = "XRPUSD"

    def current(self):
        return self._symbol

    def set(self, symbol):
        self._symbol = symbol.upper()
        print("[SYMBOL] Active Symbol ->", self._symbol)

    def available(self):
        return list(DEFAULT_SYMBOLS)


# Global singleton
symbol_service = SymbolService()
