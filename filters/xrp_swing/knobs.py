"""Per-round numeric knobs for the XRP SWING book (2026-11-04).

The admission rules on this book are the frequency/winrate dial, so every
one of them has to be measurable without editing code. Geometry already
works this way (``AEGIS_XRP_SWING_TP_PCT`` / ``_SL_PCT`` on the
strategies); this is the same contract for the selectivity rules:

    AEGIS_XRP_SWING_MAX_ADX      tape ceiling
    AEGIS_XRP_SWING_MIN_STRETCH  VWAP distance, in ATR
    AEGIS_XRP_SWING_MIN_BREACH   Bollinger breach, in ATR
    AEGIS_XRP_SWING_RSI_BUY      oversold exhaustion threshold
    AEGIS_XRP_SWING_RSI_SELL     overbought exhaustion threshold

Two rules, both deliberate:

* unset or blank means "use the strategy's own constant", so nothing
  changes until a round opts in;
* unparseable means the same, never zero. A typo must not silently make a
  filter infinitely strict (or instantly permissive) and manufacture a
  result that is really a parsing bug.
"""

from __future__ import annotations

import os

MAX_ADX_ENV = "AEGIS_XRP_SWING_MAX_ADX"
MIN_STRETCH_ENV = "AEGIS_XRP_SWING_MIN_STRETCH"
MIN_BREACH_ENV = "AEGIS_XRP_SWING_MIN_BREACH"
RSI_BUY_ENV = "AEGIS_XRP_SWING_RSI_BUY"
RSI_SELL_ENV = "AEGIS_XRP_SWING_RSI_SELL"


def number(name: str, default: float) -> float:
    """``AEGIS_*`` value for ``name``, or ``default`` when unusable."""

    raw = os.environ.get(name, "")
    raw = str(raw).strip() if raw is not None else ""
    if not raw:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def integer(name: str, default: int) -> int:
    """Integer knob; a fractional value is floored, not rejected."""

    return int(number(name, float(default)))


__all__ = [
    "MAX_ADX_ENV",
    "MIN_STRETCH_ENV",
    "MIN_BREACH_ENV",
    "RSI_BUY_ENV",
    "RSI_SELL_ENV",
    "number",
    "integer",
]
