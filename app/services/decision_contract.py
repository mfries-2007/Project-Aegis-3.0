"""Validation for the decision payload consumed by the terminal."""

from collections.abc import Mapping
from typing import Any


REQUIRED_DECISION_KEYS = frozenset(
    {
        "lifecycle",
        "prediction",
        "narrative",
        "score_breakdown",
        "market_pulse",
        "confidence",
        "strategy",
        "side",
        "entry",
        "stop_loss",
        "take_profit",
        "position_size",
        "risk",
        "reasons",
        "analysis",
        "risk_score",
        "recommended_leverage",
        "bull_probability",
        "bear_probability",
        "position_status",
        "position_message",
        "holding_confidence",
        "position",
        "trade_quality",
        "trade_grade",
        "market_bias",
        "market_state",
        "verdict",
        "trade_management",
        "targets",
        "trailing_stop",
        "break_even",
        "partial_exit",
        "leverage",
        "action",
        "entry_quality",
        "exit_signal",
        "signal_history",
    }
)


def validate_decision_payload(decision: Mapping[str, Any]) -> None:
    """Raise an explicit error when the terminal contract is incomplete."""
    missing = sorted(REQUIRED_DECISION_KEYS.difference(decision))
    if missing:
        missing_keys = ", ".join(missing)
        raise ValueError(
            f"Decision contract is missing required keys: {missing_keys}"
        )

    lifecycle = decision["lifecycle"]
    if not isinstance(lifecycle, Mapping):
        raise TypeError("Decision contract field 'lifecycle' must be a mapping")
    for key in ("stage", "message"):
        if key not in lifecycle:
            raise ValueError(
                f"Decision contract field 'lifecycle' is missing '{key}'"
            )
