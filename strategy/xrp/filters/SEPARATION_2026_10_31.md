"""XRP Donchian Breakout filter separation measurement (2026-10-31).

DEV-ONLY. Reads data/reports/xrp_donchian_trades.json, which
dump_donchian.py wrote from a 60-day dev backtest. The holdout is never
read by this file or by any parameter choice made from it.

METHOD
------
Every Donchian filter is bucketed and the win rate / profit factor /
net R of each bucket is printed. A filter that SEPARATES winners from
losers shows buckets with clearly different WR or PF. A filter that
does not is noise and must not be turned into a gate.

MEASUREMENT (29 Donchian trades, 60d dev, 2026-08-31 -> 2026-10-31)
------------------------------------------------------------------
Baseline: WR 48.3%, PF 1.867, net +13.000R.

  filter                bucket            n   WR      PF     netR
  regime                EXPANSION         29  48.3%   1.867  +13.000
  RSI14                 >=70              17  47.1%   1.778   +7.000
                        <30               12  50.0%   2.000   +6.000
  ATR14 % of entry      0.2-0.5           25  48.0%   1.846  +11.000
                        >=0.5              4  50.0%   2.000   +2.000
  MACD % of entry        0.2-0.5            4  75.0%   6.000   +5.000
                        >=0.5             13  38.5%   1.250   +2.000
                        <-0.02            12  50.0%   2.000   +6.000
  EMA20 distance %      >=0.5             29  48.3%   1.867  +13.000   <- CONSTANT
  EMA50 distance %      >=0.5             29  48.3%   1.867  +13.000   <- CONSTANT
  risk_score            10-20             25  40.0%   1.333   +5.000
                        20-30              4 100.0%      inf   +8.000
  confidence            80-90             24  45.8%   1.692   +9.000
                        70-80              5  60.0%   3.000   +4.000
  lots                  30-40             15  60.0%   3.000  +12.000
                        20-30              7  14.3%   0.333   -4.000

CONCLUSIONS
-----------
1. NO FILTER SEPARATES. The best-looking buckets (MACD 0.2-0.5% at 4
   trades, risk 20-30 at 4, lots 30-40 at 15) are all too small to
   separate signal from noise. Turning any of them into a gate on 29
   trades is the same fit-to-the-evaluation mistake already rejected
   once today: it would look like an improvement on this ledger and
   fail on the next one.

2. EMA DISTANCE IS CONSTANT, NOT A FILTER. Every one of the 29 trades
   sits >=0.5% from both EMA20 and EMA50. That is structural: a
   Donchian breakout closes beyond a 34-bar channel, and the channel
   extreme is itself well away from the moving averages, so the
   breakout candle is far from them by construction. "Trend aligned"
   confirmation therefore cannot discriminate on this strategy -- it
   is either always true or never true. Recorded so nobody re-derives
   this by trial and error.

3. RSI DOES NOT TRANSPORT FROM ORDER BLOCK. The Order Block RSI-60 cap
   was measured on Order Block's own ledger and has no bearing here:
   RSI >=70 runs 47.1% and RSI <30 runs 50.0%. Donchian is RSI-blind.

4. THE EDGE IS THE BREAKOUT, NOT A FILTER. PF 1.867 / +13R on 29
   trades is the strategy working as designed. The honest conclusion
   is not "we need a better filter" but "the sample is too small to
   tune one". A filter decision needs more trades, which means a longer
   window or more signal generation -- not a threshold picked off 29
   rows.

DECISION: NO FILTER CHANGES. Donchian ships as measured.
"""
from __future__ import annotations

from strategy.xrp.filters.donchian import (  # noqa: F401
    adx_tier,
    channel,
    regime_aligned,
)