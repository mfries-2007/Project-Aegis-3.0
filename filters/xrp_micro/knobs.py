"""Numerical knobs for the XRP MICRO book (2026-11-04).

Same contract as ``filters/xrp_swing/knobs.py``: unset or blank means the
strategy's own constant, and unparseable means the same -- never zero. A
typo must not silently make a filter infinitely strict or instantly
permissive and manufacture a result that is really a parsing bug.
"""

from __future__ import annotations

import os

STRETCH_ENV = "AEGIS_XRP_MICRO_MIN_STRETCH"
RSI_BUY_ENV = "AEGIS_XRP_MICRO_RSI_BUY"
RSI_SELL_ENV = "AEGIS_XRP_MICRO_RSI_SELL"
MAX_ADX_ENV = "AEGIS_XRP_MICRO_MAX_ADX"
TP_ATR_ENV = "AEGIS_XRP_MICRO_TP_ATR"
SL_ATR_ENV = "AEGIS_XRP_MICRO_SL_ATR"
COOLDOWN_ENV = "AEGIS_XRP_MICRO_COOLDOWN_BARS"
SESSION_START_ENV = "AEGIS_XRP_MICRO_SESSION_START"
SESSION_END_ENV = "AEGIS_XRP_MICRO_SESSION_END"
RISK_ENV = "AEGIS_XRP_MICRO_RISK_PCT"
# Which volatility regimes may trade: "all" or a comma list of
# EXPANDED / NORMAL / COMPRESSED / PANIC.
REGIMES_ENV = "AEGIS_XRP_MICRO_REGIMES"


def number(name: str, default: float) -> float:
    """``AEGIS_*`` value for ``name``, or ``default`` when unusable."""

    raw = os.environ.get(name, "")
    raw = str(raw).strip() if raw is not None else ""
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if value != value:  # NaN
        return default
    return value
