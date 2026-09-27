"""BTCUSD Squeeze Breakout — strategy/squeeze_breakout.py tuned for BTC.

Literal per-symbol file (operator spec, 2026-09-27).

BTC evidence: weak so far (round-4: scalp n=1, swing n=2, both losers).
Stays on the BTC roster at the production confidence floor (75) — the
coil-detect logic is sound and BTC coil breakouts were PF>1 in the
09-25 round — but n is far too small to tune. No overrides until then.
"""

from strategy.squeeze_breakout import SqueezeBreakoutStrategy


class BTCSqueezeBreakout(SqueezeBreakoutStrategy):

    name = "BTC Squeeze Breakout"

    # Untuned until n>=15 (pre-registered gate).
    COIL_ATR_MULT = 4.0
    STOP_ATR_MULT = 1.25
    TP_R = 2.0
