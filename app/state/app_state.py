from dataclasses import dataclass


@dataclass
class AppState:
    orderbook: object | None = None
    portfolio: object | None = None
    positions: object | None = None
    ai: object | None = None

    # Future additions
    candles: object | None = None
    indicators: object | None = None
    ticker: object | None = None
    funding: object | None = None
    trades: object | None = None
    connection: object | None = None
