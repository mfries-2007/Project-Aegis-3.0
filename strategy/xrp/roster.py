"""XRPUSD roster — the ordered strategy names allowed to trade XRP.

Mirrors strategy/btc/roster.py. Every name here is a candidate under
evaluation, not a vetted strategy: XRP has no evidence yet, and the
corpus run plus walk-forward decide which of these survive. FVG leads
because it is the only strategy in the library with a measured
post-fee positive cell, and XRP is the only instrument on
config/instruments.py that a $2 account can open.

Order matters: it is the evaluation order and the GUI display order.
"""

XRP_ROSTER = [
    "Order Block",
    "Breakout",
    "Momentum",
    "FVG",
    "ADX Pullback",
    "CHOCH",
    "VWAP Reversion",
    "MACD Momentum",
    "Range",
]

__all__ = ["XRP_ROSTER"]
