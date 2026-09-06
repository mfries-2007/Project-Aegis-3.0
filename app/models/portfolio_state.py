from dataclasses import dataclass


@dataclass
class PortfolioState:

    balance: float

    equity: float

    margin: float

    unrealized_pnl: float

    realized_pnl: float

    position: dict | None = None

    trades: int = 0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    max_drawdown: float = 0.0