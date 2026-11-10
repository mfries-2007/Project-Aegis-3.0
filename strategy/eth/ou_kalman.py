"""ETH — Kalman-filtered OU reversion (the cross-symbol port).

WHY THIS FILE EXISTS
--------------------
The BTC OU Kalman model was written for BTC and, on BTC, cannot trade at
all: one lot is ~$74 of notional, the fee-clearing stop is 0.47% of price,
and the resulting risk per lot (~$0.35) is 7% of a $5 balance against a 5%
budget. The model itself is sound, so the round-2026-11-09 measurement asked
what it does on the symbol whose ATR it is closer to, and the answer was the
only positive book in the entire family:

    ETHUSD, MODEL_TARGET_ONLY=True, 90 days, 100x, $5
        16 trades (0.18/day), WR 62.5%, net +$1.339, PF 2.08
        gross +$0.115/trade against a $0.031 fee

That is worth a real strategy file rather than a tuning flag, because it is
the one configuration in this project that clears its own fee hurdle.

WHY IT TRADES SO RARELY (measured, do not "fix" this)
-----------------------------------------------------
The edge is the rule that refuses trades. Aiming at a fee-floor target the
filter never forecast put ETH's gross at -$0.006 per trade (162 trades,
stops hit 100 times). Trading only the reversion the filter itself predicts
flips gross to +$0.115. Relaxing the multiple to buy frequency demolishes it:

    fee multiple   trades   per day    net       PF
    8x (0.94%)       16      0.18     +1.339    2.08
    6x (0.71%)       49      0.55     +0.035    1.01
    5x (0.59%)      106      1.18     -3.204    0.78
    4x               237      2.64    -14.534    0.59

Conditioning the 1.18/day band on faster reversion (half-life <= 10 or 6
bars) or tighter stops made it worse, not better: 0.51/day PF 0.56 and
0.20/day PF 0.45. The extra trades are noise, not slow reversion.

THE ONE KNOB THAT DOES BUY FREQUENCY (measured 2026-11-09)
---------------------------------------------------------
PROCESS_FRAC is how fast the fair value is allowed to drift, and it is a
knob: a slower fair value lags more, so more deviations clear the fee floor.
OBSERVATION_FRAC is NOT a knob -- observation_var and process_var scale
with it together, and the filter is invariant under that common scaling, so
0.0010 / 0.0015 / 0.0025 returned byte-identical books.

    PROCESS_FRAC   trades   per day    net       PF
    0.02              9      0.10     +0.927    2.79
    0.01             16      0.18     +1.339    2.08
    0.004            35      0.39     +1.464    1.41   <- default
    0.002            59      0.66     +0.847    1.12
    0.001            77      0.86     -1.438    0.86
    0.0005           96      1.07     -2.728    0.80

So the book is deliberately sparse, and 0.004 is where gross edge and
frequency together peak rather than where frequency is highest. Combining a
slower filter with a lower fee multiple (0.004 + 6x = 1.21/day, -2.043; 0.002
+ 6x = 1.77/day, -3.107) stays negative: past ~0.66/day the extra trades are
noise. It is the counter-example to the rest of the roster: on a 0.118% round
trip a 1-minute strategy needs roughly 0.2R of gross edge to survive, and
only the rare deviation that clears 8x the fee on its own has it.

1-2 trades/day was the standing requirement and this book does not meet it.
The measurement says why: at 1.07/day the same model returns PF 0.80.

Gate name: "OU Kalman" (registry.base_strategy_name strips the ETH prefix).
"""

from __future__ import annotations

from strategy.btc.ou_kalman import BTCOUKalman


class ETHOUKalman(BTCOUKalman):

    name = "ETH OU Kalman"

    # Inherited from the BTC model, which is the point: the model is shared,
    # only the symbol and this book's measured settings differ.
    Z_ENTRY = 2.0
    MAX_HALF_LIFE = 30
    # Inert as a standalone knob (see module docstring); kept at the model
    # default so the shared class stays the shared class.
    OBSERVATION_FRAC = 0.0015
    # Measured optimum: 0.39 trades/day at PF 1.41, the best net of any
    # process setting (0.01 -> 0.18/day PF 2.08, 0.001 -> 0.86/day PF 0.86).
    PROCESS_FRAC = 0.004
    STOP_ATR = 2.2
    FEE_MULT = 8.0
    MIN_R = 1.2

    # The measured lever: refuse to aim past what the filter forecasts.
    MODEL_TARGET_ONLY = True
