from dataclasses import dataclass


@dataclass
class MarketState:

    symbol: str

    price: float

    rsi: float | None

    macd: dict | None

    ema20: float | None

    ema50: float | None

    sma20: float | None

    volume: float | None

    atr: float | None

    adx: float | None

    funding: float | None

    open_interest: float | None

    vwap: float | None

    momentum: float | None

    bollinger: dict | None

    recommendation: str

    confidence: int
