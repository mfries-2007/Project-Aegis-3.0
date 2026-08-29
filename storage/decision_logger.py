"""
AEGIS Decision Logger
"""

from storage.data_manager import DataManager


class DecisionLogger:

    def __init__(self):

        self.manager = DataManager()

    def log(
        self,
        decision,
        symbol=None,
    ):

        if not isinstance(decision, dict):

            return None

        side = decision.get("side")

        if side not in (
            "BUY",
            "SELL",
        ):

            return None

        if symbol is None:

            symbol = decision.get(
                "symbol"
            )

        if symbol is None:

            return None

        return {
            **decision,
            "symbol": symbol,
        }