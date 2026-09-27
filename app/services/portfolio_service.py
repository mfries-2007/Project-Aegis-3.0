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
            metrics = self.paper.metrics()
            return PortfolioState(
                balance=snapshot.balance,
                equity=snapshot.equity,
                margin=snapshot.available_margin,
                unrealized_pnl=snapshot.unrealized_pnl,
                realized_pnl=snapshot.realized_pnl,
                trades=int(metrics["trades"]),
                win_rate=float(metrics["win_rate"]),
                profit_factor=float(metrics["profit_factor"]),
                max_drawdown=float(metrics["max_drawdown"]),
            )

        # Fail-soft: a wallet fetch failure (network, credentials, no
        # USD/USDT row) must not kill the whole terminal refresh — the
        # worker's build() emits nothing on an exception, so every
        # panel (positions, PnL, analytics) froze on one bad call.
        try:
            wallet = self.delta.get_wallet()
        except Exception as error:  # noqa: BLE001
            print("PortfolioService:", error)
            return PortfolioState(
                balance=0.0,
                equity=0.0,
                margin=0.0,
                unrealized_pnl=0.0,
                realized_pnl=0.0,
            )

        # The margined-positions endpoint is the exchange's own mark:
        # summing its unrealized/realized fields across open positions
        # is the honest number (verified 2026-09-27). Flat estimates
        # from entry price alone marked every position wrong.
        try:
            positions = self.delta.get_all_positions()
        except Exception as error:  # noqa: BLE001
            print("PortfolioService(positions):", error)
            positions = []
        unrealized = 0.0
        realized = 0.0
        for pos in positions or []:
            if not isinstance(pos, dict):
                continue
            if float(pos.get("size", 0) or 0) == 0:
                continue
            unrealized += float(pos.get("unrealized_pnl", 0) or 0)
            realized += float(pos.get("realized_pnl", 0) or 0)

        return PortfolioState(
            balance=float(wallet.get("balance", 0)),
            equity=float(wallet.get("balance", 0)) + unrealized,
            margin=float(wallet.get("available_balance", 0)),
            unrealized_pnl=unrealized,
            realized_pnl=realized,
        )