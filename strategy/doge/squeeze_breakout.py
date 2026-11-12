"""DOGEUSD Squeeze Breakout -- the second DOGE book that survived measurement.

Literal per-symbol file (operator spec, 2026-09-27).

REBUILT 2026-11-12, measured (90 days, native 15m bars, $30 book, maker leg
paying an absolutely-pinned 0.944% target, stop = target / 1.25):

    64 trades  0.73/day  WR 54.7%  net +17.015  PF 1.39
    fees 25.6% of gross   halves +9.577 / +7.438

Why this book and not the others measured alongside it, on the SAME bars and
the SAME geometry:

    DOGE   PF 1.39  +17.015  <- this book
    ETH    PF 1.29  +16.178
    XRP    PF 0.84  -11.292
    PAXG   PF 0.93   -0.744   (n=14)
    SOL    0 trades            (stop wider than one lot can hold)

Why 15m: the identical mechanism on 5m is PF 0.59, and on 1m the app's default
bar it fires constantly and pays fees it cannot clear. DOGE's compression is
slow and its expansion is fast -- the fee wall needs the slower bar to set the
premise and the fast one to deliver the move.

Why RR 1.25 rather than the ETH book's 2.0: measured on the same entries, RR 2
returns fewer, larger trades and DOGE's expansion does not carry the second
leg reliably. 1.25 keeps 64 of 90 days' worth of coils and both halves green.
"""

from strategy.squeeze_breakout import SqueezeBreakoutStrategy


class DOGESqueezeBreakout(SqueezeBreakoutStrategy):

    name = "DOGE Squeeze Breakout"

    # 15m bars, assembled from the live 1m feed (2026-11-12).
    RESAMPLE_MINUTES = 15

    # Absolute geometry: 0.944% target (20x the maker round trip), stop =
    # target / 1.25 = 0.755%. Pinned as a fraction, never a fee multiple --
    # the live process holds the TAKER constant, where the same multiple
    # would mean a 2.36% target and a different strategy.
    ANCHOR_TARGET_PCT = 0.00944
    ANCHOR_RR = 1.25

    # 3.6, and it STAYS 3.6 -- measured 2026-11-12, after ETH was found to want
    # a LOOSER coil (3.6 -> 5.5 doubled ETH's book). That does not transfer:
    #
    #   DOGE @ RR 1.25:  coil 3.6 +17.015 (0.73/d, PF 1.39)  <- this book
    #                    coil 4.5  +7.852 (1.26/d, PF 1.09)
    #                    coil 5.5  +2.976 (1.66/d, PF 1.02)
    #   DOGE @ RR 1.50:  coil 3.6 +10.132 (0.75/d, PF 1.19)
    #                    coil 4.5  -0.621 (1.32/d, PF 0.99)
    #                    coil 5.5  -7.504 (1.74/d, PF 0.95)
    #                    coil 7.0 -19.775 (2.09/d, PF 0.89)
    #
    # Loosening buys DOGE frequency and sells its edge: every step away from
    # 3.6 is worse, monotonically, on both payoffs. Coil depth is a per-symbol
    # property, not a house rule -- do not port ETH's value here.
    COIL_ATR_MULT = 3.6
