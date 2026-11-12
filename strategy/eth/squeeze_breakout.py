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
    # 2026-11-11 ETH REBUILD, measured (90d, 1m feed resampled to 15m, maker
    # leg paying a 0.944% target = 20x the maker round trip, stop = 0.472%):
    #
    #   91 trades  1.04/day  WR 44.0%  net +4.083  PF 1.34
    #   fees 31.9% of gross   halves +1.713 / +2.370
    #
    # A plateau, not a spike: PF 1.25 at the 16x wall and 1.32 at 24x, WR
    # steady at 43-44% -- the first ETH book above the 1.3 gate bar.
    #
    # The bar size IS the edge: the same mechanism is PF 0.59 on 5m bars.
    # RESAMPLE_MINUTES makes the live book the measured book instead of a
    # 1m squeeze book the app would otherwise trade.
    RESAMPLE_MINUTES = 15
    ANCHOR_TARGET_PCT = 0.00944
    # 2026-11-12 payoff-shape sweep, same entries, same 0.944% target:
    #
    #   RR 2.0    91 tr  1.04/d  WR 44.0%   +4.083  PF 1.34  +1.713 / +2.370
    #   RR 1.25   81 tr  0.92/d  WR 53.1%  +16.178  PF 1.29  +6.786 / +9.392
    #   RR 1.0    66 tr  0.75/d  WR 57.6%  +10.389  PF 1.26  +9.976 / +0.413
    #   RR 0.75   refused by strategy.geometry (rr < 1.0)
    #
    # 1.25 is the peak: RR 2 leaves money on the table and RR 1 trades the
    # second half away (its halves split +9.976 / +0.413).
    ANCHOR_RR = 1.25


    # Round-7 pre-registration (2026-09-29): TP 2.0R -> 2.5R. Squeeze
    # expansions are the highest-R archetype in the roster; round-5's
    # ETH scalp cell paid PF 1.51 on 8 trades with the target capping
    # the expansion. Wider target, same stop — the coil pays for it.
    COIL_ATR_MULT = 3.6
    STOP_ATR_MULT = 1.25
    TP_R = 2.5
