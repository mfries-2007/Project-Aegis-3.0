"""
Portfolio Service
"""

from app.models.portfolio_state import PortfolioState
from app.services.delta_service import DeltaService
from app.services.paper_trading_service import paper_trading_service


class PortfolioService:

    def __init__(self, paper_service=paper_trading_service):
        self.delta = DeltaService()
        self.paper = paper_service

    def build(self):
        if self.paper.enabled():
            snapshot = self.paper.snapshot()
            return PortfolioState(
                balance=snapshot.balance,
                equity=snapshot.equity,
                margin=snapshot.available_margin,
                unrealized_pnl=snapshot.unrealized_pnl,
                realized_pnl=snapshot.realized_pnl,
            )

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