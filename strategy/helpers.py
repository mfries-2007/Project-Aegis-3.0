"""
Shared helpers for the strategy layer.

The strategy engine receives an ``analysis`` mapping assembled by the
decision engines. Detector payloads are optional, so every access goes
through a defensive helper instead of indexing the mapping directly.
"""


def safe_dict(value, default=None):
    """Return ``value`` when it is a mapping, otherwise an empty dict."""
    if isinstance(value, dict):
        return value
    if default is None:
        return {}
    return default


def upper(value):
    """Uppercase a label, tolerating ``None`` and non-string values."""
    if value is None:
        return ""
    return str(value).strip().upper()


def num(value, default=None):
    """Coerce ``value`` to ``float`` when possible, else ``default``."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


def clamp(value, low=0, high=100):
    """Clamp a numeric value into ``[low, high]``."""
    if value < low:
        return low
    if value > high:
        return high
    return value


def resolve_price(analysis, default=None):
    """Best-effort lookup of the current price from an analysis mapping."""
    analysis = safe_dict(analysis)
    for key in (
        "price",
        "close",
        "last",
        "last_price",
        "mark_price",
        "mid",
    ):
        value = num(analysis.get(key))
        if value is not None:
            return value
    return default


def regime_conflicts(regime, side):
    """Return True when ``side`` fights a confirmed directional regime."""
    regime = upper(regime)
    side = upper(side)
    if regime == "TRENDING_BULL" and side == "SELL":
        return True
    if regime == "TRENDING_BEAR" and side == "BUY":
        return True
    return False


def side_from_labels(direction=None, buy_side=False, sell_side=False):
    """Resolve a trade side from detector direction / liquidity labels."""
    resolved = upper(direction)
    if resolved in ("BUY", "SELL"):
        return resolved
    if resolved == "BULLISH":
        return "BUY"
    if resolved == "BEARISH":
        return "SELL"
    if buy_side and not sell_side:
        return "SELL"
    if sell_side and not buy_side:
        return "BUY"
    return None


def in_zone(price, lower, upper_edge):
    """Return True when ``price`` sits inside ``[lower, upper_edge]``."""
    if price is None or lower is None or upper_edge is None:
        return False
    return lower <= price <= upper_edge


def make_result(
    strategy,
    valid=False,
    side=None,
    confidence=0,
    reason="",
    **extra,
):
    """Build the normalized result contract used by ``StrategyEngine``."""
    result = {
        "valid": bool(valid),
        "strategy": strategy,
        "side": side,
        "confidence": int(clamp(confidence, 0, 100)),
        "reason": reason,
    }
    result.update(extra)
    return result