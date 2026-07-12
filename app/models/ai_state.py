from dataclasses import dataclass


@dataclass
class AIState:

    recommendation: str

    confidence: int

    entry: float | None

    stop_loss: float | None

    take_profit: float | None

    market_pulse: str

    risk: str

    reasons: list[str]

    leverage: str = "--"