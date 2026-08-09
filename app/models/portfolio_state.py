from dataclasses import dataclass


@dataclass
class PortfolioState:

    balance: float

    equity: float

    margin: float

    unrealized_pnl: float

    realized_pnl: float

    position: dict | None = None