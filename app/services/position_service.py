"""
Position Service
"""

from app.services.delta_service import DeltaService


class PositionService:

    def __init__(self):
        self.delta = DeltaService()

    def build(self):
        try:
            position = self.delta.get_positions()

            if position.get("size", 0) == 0:
                return []

            return [
                {
                    "symbol": "BTCUSD",
                    "side": position.get("side", "-"),
                    "qty": position.get("size", 0),
                    "entry": position.get("entry_price", 0),
                    "pnl": position.get("unrealized_pnl", 0),
                }
            ]

        except Exception as e:
            print("PositionService:", e)

            return []