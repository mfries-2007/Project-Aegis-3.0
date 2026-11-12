"""DOGEUSD RSI(2) Reversion -- the measured 5m book.

This is the one DOGE book that survived measurement. Everything below is a
number that was read off a 90-day backtest of 5m DOGE bars with the maker leg
paying a target of 20x the maker round trip (0.944%), stop = target/2:

    5/95 extremes, stretch 3.5 ATR   456 trades  5.11/day  WR 40.4%
        net +11.619  PF 1.17  fees 47.5% of gross  halves +6.51 / +5.11

The stretch requirement, not the RSI extreme, is the edge. The curve has a
real peak rather than a fitted point:

    stretch 2.0   682 tr   7.64/d   WR 37.7%   PF 1.05
    stretch 3.0   535 tr   5.99/d   WR 39.2%   PF 1.11
    stretch 3.5   456 tr   5.11/d   WR 40.4%   PF 1.17   <- this book
    stretch 4.0   370 tr   4.14/d   WR 40.5%   PF 1.18
    stretch 4.5   263 tr   2.94/d   WR 35.0%   PF 0.93   <- cliff
    stretch 5.0   196 tr   2.19/d   WR 33.7%   PF 0.87

Two adjacent settings both positive in both halves, then a collapse, is the
signature of a threshold. 3.5 is chosen over 4.0 for the most fills at
essentially the same economics.

Rejected neighbours (all worse, all measured): extremes 4/96 (PF 1.02) and
6/94 (PF 1.11), MIN_SCORE 70 (PF 1.03), targets 25x/30x/40x (PF 1.06/1.09/
0.91), 72h holds (identical to 48h -- entries never reach the cap),
VOL_SPIKE_MULT 2.0 (inert).

CAVEAT, stated where it cannot be lost: this is a 5m book. The same values
give PF 0.95 on 1m and 0.90 on 15m. It is also still below the PF 1.3 gate
bar, so it is a measured improvement, not a promoted strategy.
"""

from strategy.rsi_reversion import RSIScalpReversionStrategy


class DOGERSIReversion(RSIScalpReversionStrategy):

    name = "DOGE RSI Reversion"

    # Measured extremes: tighter than the 10/90 default because a 0.944%
    # target needs a better win rate than 35.8% to clear its own fees.
    RSI_EXTREME_BUY = 5
    RSI_EXTREME_SELL = 95

    # The edge: price must be this far from the EMA anchor, in ATRs.
    STRETCH_ATR_MIN = 3.5

    # Fee-floor geometry, the levels the book was measured with. The parent's
    # 1R ATR geometry measured PF 0.96 at the same entries because its stops
    # sit inside the 5m noise.
    ANCHOR_TARGET_PCT = 0.00944   # 0.944% of price, the measured wall
    ANCHOR_RR = 2.0               # stop = 0.472%, the measured stop

    # THE BAR, at last (2026-11-12). The module docstring has said since 11-11
    # that this is a 5m book and that the same values give PF 0.95 on 1m -- and
    # the app fed it 1m, so the live book was the losing one. Measured on the
    # live 1m feed with the trade walk the app uses:
    #
    #   5m (this book)   457 tr  5.12/d  WR 40.0%  +65.410  PF 1.15  +32.6 / +32.8
    #   1m (was live)    997 tr 11.09/d  WR 49.2%  -58.512  PF 0.91  -16.5 / -42.0
    #   1m, RR 1.5      1218 tr 13.55/d  WR 42.5% -100.842  PF 0.90
    #   1m, 0.472% target 2048 tr 22.79/d WR 52.0% -170.655 PF 0.89
    #
    # on a $30 book: +65.410 is 218% in 90 days, with both halves positive.
    #
    # BOTH of those 5m numbers are now known to be optimistic, and the trade
    # RATE is simply wrong (measured 2026-11-12): the probe that produced them
    # stamped regime="RANGING" on every bar, which this class then waves through
    # -- so it counted trades on trending bars the live gate refuses. Re-run
    # with the engine's own regime label and the same 5m book measures
    #
    #   121 tr  1.35/d  WR 42.1%  +27.529  PF 1.24  +13.3 / +14.2   ($30, maker)
    #
    # i.e. 26% of the published trade count and PF 1.24 rather than 1.15. Still
    # positive, still both halves positive, no longer a 5-trades-a-day book.
    # See docs/REPORT_MAKER_FEES_2026_11_11.md section 17.4.
    RESAMPLE_MINUTES = 5
