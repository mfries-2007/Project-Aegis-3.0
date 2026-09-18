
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


class ExecutionModeService:
    """Select whether recommendations affect a paper account."""

    def __init__(self):
        self._mode = "ANALYSIS"

    def current(self):
        return self._mode

    def set(self, mode):
        mode = str(mode).upper()
        if mode not in ("ANALYSIS", "PAPER", "DEMO"):
            raise ValueError(
                "execution mode must be ANALYSIS, PAPER or DEMO"
            )
        self._mode = mode

    def available(self):
        return ["ANALYSIS", "PAPER", "DEMO"]


trade_mode_service = TradeModeService()
execution_mode_service = ExecutionModeService()
