from dataclasses import dataclass


@dataclass
class PositionState:

    symbol: str

    side: str

    quantity: float

    entry_price: float

    mark_price: float

    pnl: float
