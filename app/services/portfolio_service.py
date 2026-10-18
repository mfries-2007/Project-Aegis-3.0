"""
Portfolio Service
"""

from dataclasses import replace

from app.models.portfolio_state import PortfolioState
from app.services.delta_service import DeltaService
from app.services.paper_trading_service import paper_trading_service


class PortfolioService:

    # Last known good exchange reading. A transient auth rejection must
    # not blank the panel: we re-surface the previous numbers marked
    # unavailable instead of inventing zeros (2026-10-02).
    #
    # Class-level default on purpose: tests (and any future caller) that
    # build the service with __new__ skip __init__, and a missing
    # attribute here would raise inside the fail-soft handler -- exactly
    # the "one bad call freezes the terminal" failure this path exists
    # to prevent. Per-instance writes in __init__ shadow it normally.
    _last_good = None

    def __init__(self, paper_service=paper_trading_service):
        self.delta = DeltaService()
        self.paper = paper_service
        self._last_good = None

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
        # USD/USDT row) must not kill the whole terminal refresh -- the
        # worker's build() emits nothing on an exception, so every
        # panel (positions, PnL, analytics) froze on one bad call.
        #
        # It must ALSO not invent numbers. The old path returned zeros,
        # which the panel rendered as a real "$0.00": with the demo
        # edge flaking on ~1 in 3 signed reads, the operator watched a
        # healthy 14.86 testnet balance blink to zero and back on every
        # refresh. Re-surface the last known good reading with
        # available=False so the UI can show "--" instead of a lie.
        try:
            wallet = self.delta.get_wallet()
        except Exception as error:  # noqa: BLE001
            print("PortfolioService:", error)
            if self._last_good is not None:
                stale = replace(self._last_good, available=False)
                self._last_good = stale
                return stale
            return PortfolioState(
                balance=0.0,
                equity=0.0,
                margin=0.0,
                unrealized_pnl=0.0,
                realized_pnl=0.0,
                available=False,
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

        state = PortfolioState(
            balance=float(wallet.get("balance", 0)),
            equity=float(wallet.get("balance", 0)) + unrealized,
            margin=float(wallet.get("available_balance", 0)),
            unrealized_pnl=unrealized,
            realized_pnl=realized,
            available=True,
        )
        self._last_good = state
        return state
