"""ETHUSD strategy roster — one owner of "which strategies trade ETH".

The per-symbol split (2026-09-27, evidence-driven): the overnight round
confirmed MACD Momentum (PF 0.34 scalp / 0.59 swing) and Donchian
Breakout (0.53 / 0.60) cannot trade ETH — BTC's winners are ETH's
losers. ETH's own edge sits in ADX Pullback (1.94 / 2.09) and Squeeze
Breakout (4.59 scalp). MACD/Donchian stay listed in
config/strategy_config.py ETHUSD min_confidence for a future re-enable
with re-tuned geometry; they do NOT trade ETH until evidence says so.
"""

ETH_ROSTER = [
    "Squeeze Breakout",
    "ETH RSI Reversion",
    "ADX Pullback",
    "Breakout",
    "Range",
    # Liquidity Sweep RETIRED 2026-10-02 (round-8 verdict): cumulative
    # −19.65 over three rounds with no green cell on either symbol —
    # the sweep signal does not pay its fees in this regime. Class kept
    # as research tree; min_confidence entry retained for re-enable.
    "FVG",
    "Order Block",
    "CHOCH",
    "VWAP Reversion",
    # 09-30 research ports — SCALP-only (mode_disabled on SWING),
    # first evidence in round 7.
    "ETH VWAP Band Scalp",
    "ETH BB RSI Reversion",
    "ETH Keltner Squeeze",
    # 2026-11-09: the cross-symbol port (strategy/eth/ou_kalman.py). The
    # only book in the family with a positive gross edge per trade
    # (+$0.115 vs a $0.031 fee), and deliberately sparse at 0.18/day.
    "OU Kalman",
]
