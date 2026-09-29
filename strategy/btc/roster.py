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
    "Liquidity Sweep",
    "FVG",
    "Order Block",
    "CHOCH",
    "VWAP Reversion",
    "BTC RSI Reversion",
]
