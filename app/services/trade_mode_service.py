
class TradeModeService:

    def __init__(self):
        self._mode = "SCALP"

    def current(self):
        return self._mode

    def set(self, mode):
        mode = str(mode).upper()

        if mode not in ("SCALP", "SWING"):
            return

        self._mode = mode
        print("[TRADE MODE] Active Mode ->", self._mode)

    def available(self):
        return [
            "SCALP",
            "SWING",
        ]


trade_mode_service = TradeModeService()

