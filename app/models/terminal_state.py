from dataclasses import dataclass

from app.models.market_state import MarketState
from app.models.portfolio_state import PortfolioState
from app.models.ai_state import AIState
from app.models.position_state import PositionState


@dataclass
class TerminalState:

    market: MarketState

    portfolio: PortfolioState

    positions: list[PositionState]

    orderbook: dict | None

    ai: AIState