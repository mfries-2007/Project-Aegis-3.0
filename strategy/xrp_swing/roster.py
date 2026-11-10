"""XRPUSD SWING roster — exactly two strategies.

Deliberately two, not thirteen:

    VWAP Stretch Reversion   the fade of a displacement from VWAP
    Range Fade Reversion     the fade of a Bollinger breach at an extreme

They share a thesis (price returns to a mean it has left) but fire on
different evidence — distance from VWAP vs a volatility-band breach — so
together they cover both a quiet drift away from the mean and a sharp
flush through a band. Everything else on the XRP roster is a trend or
breakout entry, which structurally cannot hold a 75% win rate at any
honest geometry (a 2R target needs 33% break-even; it does not need
75%).
"""

XRP_SWING_ROSTER = [
    "Swing VWAP Reversion",
    "Swing Range Reversion",
]

__all__ = ["XRP_SWING_ROSTER"]
