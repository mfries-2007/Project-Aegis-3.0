"""XRP — Kalman-filtered OU reversion (XRP parameterisation).

Same model as the BTC version (see strategy/btc/ou_kalman.py), tuned for a
symbol whose 1m ATR is roughly 4x BTC's in percentage terms. Only the
parameters differ, which is the point: one model, one owner, and the
per-symbol file carries nothing but its own numbers.

XRP-specific choices and why:
    Z_ENTRY 1.9      XRP deviates further from its filtered fair value
                     before reverting than BTC does; 2.0 was leaving the
                     profitable tail untraded.
    MAX_HALF_LIFE 30 XRP reverts faster, so a slow half-life is more likely
                     to be a trend than a stretch.
    STOP_ATR 2.0     slightly tighter: the same ATR is a smaller absolute
                     distance, and 2.2 was letting losers run into fee drag.
"""

from __future__ import annotations

from strategy.btc.ou_kalman import BTCOUKalman


class XRPOUKalman(BTCOUKalman):

    name = "XRP OU Kalman"

    Z_ENTRY = 1.9
    MAX_HALF_LIFE = 20
    OBSERVATION_FRAC = 0.0012
    STOP_ATR = 2.0
    MIN_R = 1.2
    # XRP's 1m reversion distances are small, so aiming at a fee-floor
    # target the filter never predicted is what kept this book at PF ~0.75.
    MODEL_TARGET_ONLY = True
