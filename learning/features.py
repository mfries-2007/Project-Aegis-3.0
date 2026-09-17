"""
Feature extraction for the learning database.

Features are deterministic, explainable, and independent of live data —
the same record always produces the same vector, so results are
reproducible and auditable.
"""

from config.constants import DEFAULT_FEE_RATE


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def build_feature_vector(record, fee_rate=DEFAULT_FEE_RATE):
    """
    Build an explainable feature vector from one trade record.

    Returns a dict of {feature_name: float|None}. None means "unknown";
    training skips None values instead of inventing defaults.
    """
    entry = _number(record.get("entry"))
    stop = _number(record.get("stop_loss"))
    target = _number(record.get("take_profit"))
    exit_price = _number(record.get("exit_price"))
    leverage = _number(record.get("leverage"))
    quantity = _number(record.get("quantity"))
    confidence = _number(record.get("confidence"))
    rsi = _number(record.get("rsi") or record.get("context_rsi"))

    risk_distance = None
    if entry is not None and stop is not None:
        risk_distance = abs(entry - stop) or None

    reward_distance = None
    if target is not None and entry is not None:
        reward_distance = abs(target - entry) or None

    risk_reward_ratio = None
    if risk_distance and reward_distance:
        risk_reward_ratio = reward_distance / risk_distance

    planned_risk_amount = None
    if risk_distance and quantity:
        planned_risk_amount = risk_distance * quantity

    fee_drag = None
    if entry and quantity:
        fee_drag = 2 * fee_rate * entry * quantity

    # Market state at entry (joined from the decision context).
    atr = _number(record.get("atr"))
    ema20 = _number(record.get("ema20"))
    ema50 = _number(record.get("ema50"))
    spread = _number(record.get("spread"))

    ema_gap_pct = None
    if ema20 is not None and ema50 and ema50 != 0:
        ema_gap_pct = (ema20 - ema50) / ema50 * 100

    atr_pct = None
    if atr is not None and entry:
        atr_pct = atr / entry * 100

    # Regime alignment: did the trade side agree with the recorded regime
    # direction at entry? 1.0 aligned, 0.0 opposed, None when unknown.
    regime = str(record.get("regime") or "").upper()
    side = str(record.get("side") or "").upper()
    regime_matches_side = None
    if regime and side in ("BUY", "SELL"):
        if "BULL" in regime:
            regime_matches_side = 1.0 if side == "BUY" else 0.0
        elif "BEAR" in regime:
            regime_matches_side = 1.0 if side == "SELL" else 0.0

    features = {
        "risk_reward_ratio": risk_reward_ratio,
        "risk_distance_pct": (
            risk_distance / entry if risk_distance and entry else None
        ),
        "leverage": leverage,
        "planned_risk_amount": planned_risk_amount,
        "fee_drag": fee_drag,
        "confidence": confidence,
        "regime_matches_side": regime_matches_side,
        "rsi": rsi,
        "side_is_buy": 1.0 if record.get("side") == "BUY" else 0.0,
        # Market-state features (None when the context was not captured;
        # training skips None values instead of imputing).
        "ema_gap_pct": ema_gap_pct,
        "atr_pct": atr_pct,
        "spread": spread,
        "result": record.get("result"),
    }
    return features


FEATURE_NAMES = [
    "risk_reward_ratio",
    "risk_distance_pct",
    "leverage",
    "planned_risk_amount",
    "fee_drag",
    "confidence",
    "regime_matches_side",
    "rsi",
    "side_is_buy",
    "ema_gap_pct",
    "atr_pct",
    "spread",
]
