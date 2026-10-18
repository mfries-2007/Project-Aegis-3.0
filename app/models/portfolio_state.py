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

    # False when the exchange read failed and the numbers above are the
    # LAST KNOWN GOOD values, not a fresh reading (2026-10-02). The demo
    # edge rejects roughly 1 in 3 signed requests with a misleading
    # `expired_signature`; the previous fail-soft path turned that into
    # a fabricated 0.0, which the panel rendered as a real "$0.00", so
    # the operator watched a healthy testnet balance flicker to zero and
    # back on every refresh. The panel shows "--" when this is False, so
    # a transport blip is never mistaken for a wiped account.
    available: bool = True
