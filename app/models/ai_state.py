from dataclasses import dataclass


@dataclass
class AIState:

    recommendation: str

    confidence: float

    strategy: str

    side: str

    entry: float | None

    stop_loss: float | None

    take_profit: float | None

    position_size: float

    risk: str

    reasons: list

    analysis: dict

    risk_score: float

    bull_probability: float

    bear_probability: float

    position_status: str

    position_message: str

    holding_confidence: float

    position: dict

    trade_quality: int

    trade_grade: str

    market_bias: dict

    market_state: str

    verdict: dict

    recommended_leverage: int

    trade_management: dict

    action: str

    entry_quality: str

    exit_signal: str

    signal_history: list

    targets: dict

    trailing_stop: float | None

    break_even: float | None

    partial_exit: dict

    leverage: int

    score_breakdown: dict

    narrative: list

    prediction: dict | None = None

    lifecycle: str = "WAITING"

    lifecycle_message: str = ""
