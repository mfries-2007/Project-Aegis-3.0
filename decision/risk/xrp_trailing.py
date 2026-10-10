"""XRP trailing — compatibility shim onto decision.risk.adaptive_trailing.

The balance-aware trailing stop and trailing take-profit this file first
drafted are now owned by `decision/risk/adaptive_trailing.py`, which
resolves every rule through config/instruments, decision.risk.fee_wall
and decision.risk.liquidation instead of hardcoding anything for XRP.

XRP remains the first consumer (it is the only instrument a $2-$4
balance can open a position on), but the module is multi-symbol by
construction: adding BTC or ETH back is a registry entry, not a code
change. The earlier names are re-exported so nothing that imported the
draft breaks.
"""

from __future__ import annotations

from decision.risk.adaptive_trailing import (  # noqa: F401
    LIQUIDATION_BUFFER,
    MARGIN_LOSS_CAP,
    TP_TRAIL_ACTIVATION_R_MULT,
    TRAIL_LOCK_FRACTION,
    TRAIL_STOP_FRACTION,
    TRAIL_TP_FRACTION,
    TrailPlan,
    trail_plan,
    trail_stop,
    trail_take_profit,
)

# Legacy names from the 2026-10-09 draft.
trailing_stop_loss = trail_stop
trailing_take_profit = trail_take_profit
TrailingLevels = TrailPlan


def trail_both(*args, **kwargs):
    """Old name for :func:`trail_plan` (both levels, one call)."""
    return trail_plan(*args, **kwargs)


__all__ = [
    "trail_stop",
    "trail_take_profit",
    "trail_plan",
    "trail_both",
    "trailing_stop_loss",
    "trailing_take_profit",
    "TrailPlan",
    "TrailingLevels",
]
