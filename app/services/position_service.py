"""
Position Service
"""

from app.services.delta_service import DeltaService
from app.services.symbol_service import symbol_service


class PositionService:

    def __init__(self):

        self.delta = DeltaService()
        self.symbol = symbol_service

    def build(self):

        try:

            positions = self.delta.get_positions()

            current = self.symbol.current()

            if not positions:

                return []

            rows = []

            if isinstance(positions, dict):
                positions = [positions]

            for pos in positions:

                product = (
                    pos.get("product_symbol")
                    or pos.get("symbol")
                    or ""
                )

                if product != current:
                    continue

                if float(pos.get("size", 0)) == 0:
                    continue

                rows.append({

                    "symbol": product,

                    "side": pos.get("side", "-"),

                    "qty": pos.get("size", 0),

                    "entry": pos.get("entry_price", 0),

                    "pnl": pos.get("unrealized_pnl", 0),

                })

            return rows

        except Exception as e:

            print("PositionService:", e)

            return []