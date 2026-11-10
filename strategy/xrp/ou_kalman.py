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
    # MEASURED 2026-11-10: this is what makes the book inert. Model-target-
    # only requires the forecast to clear the 8x fee floor (0.944% of
    # price), but on XRP 1m the filter's median predicted reversion is
    # 0.36x that floor, only 4.2% of 18,120 z-qualified bars reach 1x, and
    # 0.0% reach 8x -- so the 90d gate returns 0 trades at 100x.
    # Coarser bars make the floor reachable (15m: 221 trades, 2.51/day) and
    # the edge still is not there (PF 0.68). This book has no positive
    # configuration at $5/100x; it is kept as the honest negative control
    # rather than tuned into a positive-looking one.
    MODEL_TARGET_ONLY = True
