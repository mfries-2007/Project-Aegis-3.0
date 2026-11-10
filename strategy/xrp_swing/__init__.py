"""XRPUSD SWING — the two strategies, one symbol, one mode (2026-11-03).

Scope decision (operator's standing order): one symbol, one mode, TWO
strategies, tuned until they are live-viable. Not a roster of thirteen
hoping one fires. Everything here is XRP SWING only; the BTC/ETH/DOGE
books are untouched.

Both strategies are mean-reversion, and both are *geometry-first*: the
target is chosen from the fee schedule (a maker round trip is 0.04% of
notional, so a 0.42% target keeps the fee share at ~10%) and the stop is
chosen from the 100x margin (at 100x the whole margin is 1% of price, so
the stop sits at 0.46% — inside half of it). The signal decides WHEN;
the arithmetic decides HOW FAR. That order matters, because the cell's
measured history is a book that was right and still lost to fees.
"""

from strategy.xrp_swing.range_fade import XRPSwingRangeReversion
from strategy.xrp_swing.roster import XRP_SWING_ROSTER
from strategy.xrp_swing.vwap_stretch import XRPSwingVWAPReversion

__all__ = [
    "XRP_SWING_ROSTER",
    "XRPSwingRangeReversion",
    "XRPSwingVWAPReversion",
]
