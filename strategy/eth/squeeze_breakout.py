"""ETHUSD Squeeze Breakout — strategy/squeeze_breakout.py tuned for ETH.

Literal per-symbol file (operator spec, 2026-09-27).

ETH evidence: the 09-26 round's ETH standout (PF 4.59 scalp). Round-4
came back to earth (n=7 WR 29% net +0.22) — still ETH's best scalp net.
Coil breakouts suit ETH's compression-expansion character. Keep the
shared geometry, nudge the coil tightness threshold: ETH coils need to
be tighter before a breakout is meaningful (4.0 -> 3.6 ATR).
"""

from strategy.squeeze_breakout import SqueezeBreakoutStrategy


class ETHSqueezeBreakout(SqueezeBreakoutStrategy):

    name = "ETH Squeeze Breakout"

    # Round-7 pre-registration (2026-09-29): TP 2.0R -> 2.5R. Squeeze
    # expansions are the highest-R archetype in the roster; round-5's
    # ETH scalp cell paid PF 1.51 on 8 trades with the target capping
    # the expansion. Wider target, same stop — the coil pays for it.
    COIL_ATR_MULT = 3.6
    STOP_ATR_MULT = 1.25
    TP_R = 2.5
