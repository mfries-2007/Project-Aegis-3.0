"""
Dashboard Data Model

Shared data object between backend and UI.
"""

from dataclasses import dataclass


@dataclass(slots=True)
class DashboardData:

    # Market
    symbol: str

    price: float

    # Indicators
    rsi: float

    ema: float

    sma: float

    macd: float

    # AI
    recommendation: str

    score: int

    confidence: str

    # Portfolio
    balance: float
