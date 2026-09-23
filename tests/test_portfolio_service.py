"""PortfolioService.build fail-soft semantics.

Regression: a wallet fetch error (network, credentials, no USD/USDT
row) used to raise out of build(), killing the whole terminal refresh —
the worker emits nothing on an exception, so positions, PnL and every
panel froze until the process restarted.
"""

from app.models.portfolio_state import PortfolioState
from app.services.portfolio_service import PortfolioService


class _FakeDelta:
    def __init__(self, error=None, wallet=None):
        self._error = error
        self._wallet = wallet

    def get_wallet(self):
        if self._error is not None:
            raise self._error
        return self._wallet


class _PaperDisabled:
    def enabled(self):
        return False


def test_build_fails_soft_on_wallet_error():
    service = PortfolioService.__new__(PortfolioService)
    service.delta = _FakeDelta(error=RuntimeError("HTTP 401"))
    service.paper = _PaperDisabled()

    state = service.build()

    assert isinstance(state, PortfolioState)
    assert state.balance == 0.0
    assert state.equity == 0.0
    assert state.unrealized_pnl == 0.0
    assert state.realized_pnl == 0.0


def test_build_returns_wallet_when_healthy():
    service = PortfolioService.__new__(PortfolioService)
    service.delta = _FakeDelta(wallet={"balance": "12.5"})
    service.paper = _PaperDisabled()

    state = service.build()

    assert state.balance == 12.5
    assert state.margin == 0.0
