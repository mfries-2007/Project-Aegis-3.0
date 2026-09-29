"""ETHUSD ADX Pullback — strategy/adx_pullback.py tuned for ETH.

Literal per-symbol file (operator spec, 2026-09-27). ETH's ADX Pullback
is edited HERE. ETH's own edge: PF 1.94 scalp / 2.09 swing in the 09-26
round — the ONLY strategy positive on ETH in both modes that round.

Round-4 (09-27) cooled it: scalp n=24 WR 25% gross +0.35 net -0.80
(fees flipped it), swing n=8 WR 0% net -2.76. Diagnosis: ETH ranges
harder than BTC, so the Wilder 25.0 trend bar passes strategies into
chop; and the 1.25x stop sits inside ETH's mean-reversion noise band.
ETH tuning widens the trend bar and the stop; TP untouched.
"""

from strategy.adx_pullback import ADXPullbackStrategy


class ETHADXPullback(ADXPullbackStrategy):

    name = "ETH ADX Pullback"

    # ETH tuning (evidence: round-4 loss anatomy + round-5 profit
    # anatomy, 2026-09-29):
    # - Trend bar 25 -> 28: only trade when the trend is UNAMBIGUOUS.
    # - Stop 1.25x -> 1.6x ATR: ETH pullbacks are deeper before
    #   continuation; 1.25x put the stop inside the noise band.
    # - TP 2.0R -> 2.5R: winners were already paying +2.5R average
    #   (round-5: 14/43 TP exits, avgWin $2.33 vs avgLoss $1.04) — the
    #   target truncated the tail the trend strategies exist to catch.
    #   Pre-registered for round 7: n>=20 per mode, retire if PF < 0.8.
    ADX_TREND_BAR = 28.0
    STOP_ATR_MULT = 1.6
    TP_R = 2.5
