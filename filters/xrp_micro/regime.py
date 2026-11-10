"""XRP MICRO -- regime gates for a 1m/5m book (2026-11-04).

A micro reversion strategy fails in two specific states and succeeds in
one, so this module names them instead of leaving it to the signal:

* **Too quiet** -- volatility below the cost floor. There is no 0.40%
  move to take, so the only thing the book collects is fees.
* **Panic** -- the top of the volatility distribution. Mean reversion
  works because deviations are noise; in a panic they are information,
  and the "stretch" keeps stretching. This is where a 1.20% stop dies.
* **Normal expansion** -- the tradeable middle: enough range to pay the
  cost, not enough to be a trend.

The gates are quantile-based on a trailing window rather than fixed
numbers, because XRP's absolute volatility drifts by 3-4x across a year
and a fixed threshold would silently switch the book off for months.
"""

from __future__ import annotations

# Volatility percentile bands over the trailing lookback.
COMPRESSED_MAX = 0.20
PANIC_MIN = 0.90

# An ADX above this is a directional tape; fading it is a trend donation.
FLAT_ADX_MAX = 32.0


def volatility_regime(atr_pct_rank, compressed_max=COMPRESSED_MAX, panic_min=PANIC_MIN):
    """Label a volatility state from its trailing percentile (0..1).

    ``None`` (not enough history) is treated as NORMAL: refusing to trade
    forever because an indicator is still warming up is its own failure.
    """

    if atr_pct_rank is None:
        return "NORMAL"
    if atr_pct_rank <= compressed_max:
        return "COMPRESSED"
    if atr_pct_rank >= panic_min:
        return "PANIC"
    return "EXPANDED"


def regime_ok(atr_pct_rank, allow=("EXPANDED", "NORMAL")):
    """Return ``(allowed, regime, reason)`` for the volatility gate."""

    regime = volatility_regime(atr_pct_rank)
    if regime in allow:
        return True, regime, ""
    if regime == "COMPRESSED":
        return False, regime, "compressed tape: no range to pay the cost"
    if regime == "PANIC":
        return False, regime, "panic tape: stretches do not revert"
    return False, regime, f"regime {regime} excluded"


def flat_enough(adx, max_adx=FLAT_ADX_MAX):
    """True when the tape is not directional enough to punish a fade."""

    if adx is None:
        return True
    return float(adx) <= float(max_adx)


def session_ok(timestamp, start_hour=0, end_hour=24):
    """UTC session window (hours). Default is all day.

    Kept as a gate rather than a constant because XRP's reversion edge is
    not uniform across the day -- the thin hours produce stretches that
    are really the start of a move. The lab measures the hourly split
    before any window is enabled.
    """

    if timestamp is None:
        return True
    if start_hour == 0 and end_hour >= 24:
        return True
    hour = int((int(timestamp) // 3600) % 24)
    if start_hour <= end_hour:
        return start_hour <= hour < end_hour
    # Window that wraps midnight.
    return hour >= start_hour or hour < end_hour
