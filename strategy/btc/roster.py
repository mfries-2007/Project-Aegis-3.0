"""BTCUSD strategy roster — one owner of "which strategies trade BTC".

The per-symbol split (2026-09-27, operator decision after the overnight
round): Donchian Breakout (PF 1.53) and MACD Momentum (PF 1.50) are
BTC's flagships — ADX Pullback PF 2.07 but n=3, still collecting.
The names here are the strategy ``name`` attributes; the classes stay
shared in strategy/ (per-symbol geometry differences come through
config/strategy_config.py moulding, not duplicated code).
"""

BTC_ROSTER = [
    "MACD Momentum",
    "Donchian Breakout",
    "Squeeze Breakout",
    "ADX Pullback",
    "Breakout",
    "Range",
    # Liquidity Sweep RETIRED 2026-10-02 (round-8 verdict): three rounds
    # of evidence, −19.65 cumulative, ZERO green cells (BTC swing 0/5
    # twice, ETH swing 1/5, BTC scalp 0/1). Same retirement standard as
    # Pullback (PF 0.47). Class kept in strategy/liquidity_sweep.py as
    # research tree; min_confidence entry retained for re-enable.
    "FVG",
    "Order Block",
    "CHOCH",
    "VWAP Reversion",
    "BTC RSI Reversion",
    # 09-30 research ports — SCALP-only (mode_disabled on SWING),
    # first evidence in round 7.
    "BTC VWAP Band Scalp",
    "BTC BB RSI Reversion",
    "BTC Keltner Squeeze",
]
