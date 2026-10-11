"""XRPUSD Donchian Breakout — the turtle channel, tuned on XRP's own tape.

Literal per-symbol file (operator spec, 2026-09-27): XRP's Donchian is
edited HERE. The shared `strategy/donchian_breakout.py` keeps the signal
logic; this file carries the measured tuning and the evidence behind it.

THE MEASUREMENT (2026-10-10)
----------------------------
    python -X utf8 -m tools.donchian_range_scan --symbol XRPUSD \
        --channels 20,34,55,89 --fee-wall 0.00472

51,455 1m candles, stop 1.5xATR (or 0.75x penetration), TP 2.0R,
240-bar horizon, judged at the wall the risk module actually enforces
(0.472% — see MIN_STOP_FRACTION below):

    channel  breakouts  viable   pass%     avgR   totalR  R/breakout
         20       7111      78    1.1%   +0.022     1.71      0.0002
         34       5146      63    1.2%   +0.123     7.73      0.0015
         55       3788      52    1.4%   +0.014     0.73      0.0002
         89       2726      50    1.8%   +0.056     2.78      0.0010

A finer grid around the winner (26, 30, 34, 38, 42) put 26/30/34 within
noise of each other (+0.0014 / +0.0014 / +0.0015 R per breakout) and
collapsed the edge from 38 out (+0.0006, +0.0002). 34 is the pick: it
holds the best per-breakout expectancy of the tested set, it is the same
20 -> 34 widening ETH's Donchian already measured (2026-09-26), and a
channel period is not something to fit to the third decimal on one
35-day archive.

WHAT THE MEASUREMENT ALSO SHOWED
--------------------------------
At this channel, 5,146 breakouts fire and **63 survive the 0.472% wall** —
1.2%. The same window judged against the strategy's own shared 0.25% gate
passes 563 of 4,351 (12.9%). That 10x gap is the whole reason this file
exists: a stop that clears 0.25% of price on XRP does not clear the taker
wall, and the scan's two numbers are the same tape measured against the
gate and against the wall. The XRP class therefore adopts the WALL as its
gate, so the strategy and the risk layer agree about which breakouts are
worth firing.

STILL AN UNPROVEN STRATEGY
--------------------------
This is a signal-level measurement, not an engine backtest: it says the
fee-wall survivors have positive expectancy per trade (+0.123R over 63
trades, 38.1% winners at a 2R target), not that the engine will reproduce
it through geometry, sizing, funding and 100x liquidation constraints. It
enters the roster on the same pre-registered gate as every other port
(docs/ROUND_CHANGES.md pattern): if the engine legs do not clear the
fee-share and PF bars against the existing XRP roster, it is retired.
"""

from strategy.donchian_breakout import DonchianBreakoutStrategy


class XRPDonchianBreakout(DonchianBreakoutStrategy):

    name = "XRP Donchian Breakout"

    # Measured above: the best per-breakout expectancy of the tested
    # channels, and the same 20 -> 34 widening ETH's Donchian measured.
    CHANNEL_PERIOD = 34

    # Unchanged from the shared turtle geometry — the sweep measured AT
    # this geometry, so changing it here would invalidate its numbers.
    STOP_ATR_MULT = 1.5
    TP_R = 2.0

    # 0.472% — the list-tier taker round trip over a 0.25 maximum share
    # of risk (decision/risk/fee_wall.min_stop_fraction, which returns
    # the same value for every registered symbol). The shared default is
    # 0.0025; XRP adopts the real wall because the measured cost of
    # pretending otherwise is 500 breakouts per 35 days that the risk
    # layer would then refuse or widen downstream.
    MIN_STOP_FRACTION = 0.00472
