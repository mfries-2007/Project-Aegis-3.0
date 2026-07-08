"""
Terminal State Service

Creates the complete state used by the GUI.
"""

from app.services.market_state_service import MarketStateService
from app.models.portfolio_state import PortfolioState
from app.models.ai_state import AIState
from app.models.terminal_state import TerminalState

class TerminalStateService:

    def __init__(self):

        self.market = MarketStateService()

    def build(self):

        return TerminalState(

    market=self.market.build(),

    portfolio=PortfolioState(

        balance=0,

        equity=0,

        margin=0,

        unrealized_pnl=0,

        realized_pnl=0,

    ),

    positions=[],

    orderbook=None,

    ai=AIState(

        recommendation="WAIT",

        confidence=0,

        entry=None,

        stop_loss=None,

        take_profit=None,

        market_pulse="Neutral",

        risk="Unknown",

        reason="Initializing",

    ),

)