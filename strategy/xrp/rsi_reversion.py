"""XRPUSD RSI(2) Reversion — per-symbol mould of the Connors engine.

WHY XRP HAD NONE (2026-11-01)
-----------------------------
The XRP win-rate campaign measured 126 trades over 50 days at TP 0.6R and
got **63.5% WR against a 62.5% break-even** — i.e. ~1 point of edge, and
fees (195% of gross) turned it negative. That is not a filter problem: the
XRP roster is entirely trend/breakout (Order Block, Breakout, Momentum,
Donchian, ADX Pullback, FVG, CHOCH). Trend entries structurally produce
30-45% WR at 2R+, and cannot produce 75% at any honest geometry.

The reversion engines (RSI(2) Connors, Bollinger+RSI) existed in the
library for BTC and ETH only. XRP had VWAP Reversion and nothing else in
that family, so the strategy that is *designed* to hold a 70-80% win rate
was simply absent from the cell under test.

XRP mould rationale: XRP is faster and choppier than ETH around the same
timeframe, so the extremes are shallower and the snap-back is quicker.

  * shallower extremes (RSI2 < 13 / > 87) fire more often than the
    shared 10/90 without reaching the "still falling" tail;
  * stretch bar 1.0 ATR (ETH 1.0, shared 1.2) — XRP travels less before
    reverting;
  * stop 1.5x 5m ATR: XRP wicks are long, and the shared 1.5 is already
    the ETH floor, so it is kept rather than tightened;
  * TP 1.0R — the fee wall runs this cell, not the win rate: a 0.6R
    target on a 5m-ATR stop cannot pay a 0.472% taker round trip on a
    ~$2.00 XRP price.

This file is a mould only; the signal logic is the shared engine, exactly
as strategy/eth/rsi_reversion.py is.
"""

from strategy.rsi_reversion import RSIScalpReversionStrategy


class XRPRSIReversion(RSIScalpReversionStrategy):

    name = "XRP RSI Reversion"

    # XRP mould: choppier than ETH -> shallower extremes fire more.
    RSI_EXTREME_BUY = 13
    RSI_EXTREME_SELL = 87
    STRETCH_ATR_MIN = 1.0
    STOP_ATR_MULT = 1.5
    TP_R = 1.0
