"""BTCUSD ADX Pullback — strategy/adx_pullback.py tuned for BTC.

Literal per-symbol file (operator spec, 2026-09-27).

BTC evidence: PF 2.07 on round-4 scalp but n=3 — promising, still
collecting (the pre-registered gate needs n>=15 before any tuning is
trusted). Constants stay at the shared Wilder defaults; this file
exists so BTC-specific changes land here, not in the shared class.
"""

from strategy.adx_pullback import ADXPullbackStrategy


class BTCADXPullback(ADXPullbackStrategy):

    name = "BTC ADX Pullback"

    # Untuned by design until n>=15 (pre-registered gate).
    ADX_TREND_BAR = 25.0
    STOP_ATR_MULT = 1.25
    TP_R = 2.0
