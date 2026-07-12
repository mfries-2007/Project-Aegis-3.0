"""
Portfolio Service
"""

from app.models.portfolio_state import PortfolioState
from app.services.delta_service import DeltaService


class PortfolioService:

    def __init__(self):
        self.delta = DeltaService()

    def build(self):
        wallet = self.delta.get_wallet()

        print("\n========== WALLET ==========")
        print(wallet)
        print("============================\n")

        return PortfolioState(
            balance=float(wallet.get("balance", 0)),
            equity=float(wallet.get("balance", 0)),
            margin=float(wallet.get("available_balance", 0)),
            unrealized_pnl=0,
            realized_pnl=0,
        )