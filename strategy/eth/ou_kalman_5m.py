"""ETH OU Kalman measured on 5-minute bars: the frequency leg.

WHY A SEPARATE BOOK
-------------------
The 1-minute ETH book is the only positive model-target book at the 8x fee
floor, and it is deliberately sparse: 0.40 trades/day. The 5-minute bar is
long enough for the same model's forecast to clear the same 0.944% floor more
often, so this leg adds throughput without touching the fee multiple.

MEASURED (90d, $5, 100x, 8x, model-target-only)
-----------------------------------------------
    PROCESS_FRAC  trades  /day  WR     net      PF
    0.002         130     1.46  43.1%  -2.987   0.81
    0.006          67     0.75  44.8%  -0.965   0.88
    0.008          58     0.65  51.7%  +0.807   1.13   <-- this book
    0.009          54     0.60  51.9%  +0.719   1.13
    0.010          52     0.58  51.9%  +0.843   1.15

Merged with the two 1-minute books (eth_ou + btc_ou), one position at a time
and with overlapping entries dropped: 91 trades, 1.02/day, +2.687 net,
PF 1.29, both 45-day halves positive. The 1-minute book alone is 0.40/day,
so this leg is what turns the portfolio into a ~1 trade/day account.

ENGINE VERDICT (2026-11-10): 0 TRADES, TWICE
--------------------------------------------
Registered and gate-addressable, but NOT in the live roster:

    tools.strategy_gate --symbol ETHUSD --strategy "OU Kalman 5m"         --days 90 --leverage 100 --balance 5 --resolution 5m
    -> 0 trades, passed=False            (25921 bars, 306s)
    -> 0 trades again with AEGIS_MIN_RR=1.0

TWO BLOCKERS, BOTH MEASURED
---------------------------
Instrumenting decision.trade_filter over 4000 bars (3824 filter calls, 40
strategy candidates) named them:

  1. RISK/REWARD. The model aims at ~1R, so candidate rr is p50 1.06 (range
     0.54-2.57). SWING's MIN_RR default of 2.0 refused 3822 of 3824 calls
     with "Risk Reward below 2".
  2. SIZING. With AEGIS_MIN_RR=1.0 the filter APPROVED 21 of the 40
     candidates and the engine still opened nothing. The median stop is
     1.29% of price; $5 at a 0.01 ETH lot with a 5% risk budget ($0.25) can
     only size a stop of 1.24% or tighter before the position rounds to zero.

The seam is not the problem: all 40 arrive with fee_wall_ok, tp_floor_ok,
structural_ok and confidence 88-92 against a 68/70 floor.

Tightening the stop to fit the lot destroys the edge it was carrying:
STOP_ATR 2.2 -> 0.65/day at PF 1.13; 1.5 -> 0.68/day at PF 0.93;
1.2 -> 0.57/day at PF 0.55; 1.0 -> 0.34/day at PF 0.29. A reversion book
needs room to breathe, and at $5 the room does not fit inside one lot. That
is why this leg is registered and gate-addressable but not enabled.

TIMEFRAME
---------
These numbers come from 5-minute bars. Fed 1-minute bars the same class is a
different, unmeasured book, so the engine must be run at `--resolution 5m`
(tools.strategy_gate accepts it) before any verdict is quoted.
"""

from __future__ import annotations

from strategy.eth.ou_kalman import ETHOUKalman


class ETHOUKalman5m(ETHOUKalman):

    name = "ETH OU Kalman 5m"

    # The clock this book was measured on. Read by tooling; the model itself
    # is resolution-agnostic and simply evaluates the bars it is handed.
    RESOLUTION = "5m"

    # 0.008 is the measured knee: 0.002 buys frequency and loses money,
    # 0.010 is slightly better in PF but trades less.
    PROCESS_FRAC = 0.008
    MAX_HALF_LIFE = 30
    OBSERVATION_FRAC = 0.0015
    STOP_ATR = 2.2
    FEE_MULT = 8.0
    MIN_R = 1.2
    MODEL_TARGET_ONLY = True
