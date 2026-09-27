"""ETHUSD Order Block — strategy/order_block.py tuned for ETH.

Literal per-symbol file (operator spec, 2026-09-27).

ETH evidence: swing n=3 WR 33% net +0.05 (breakeven-ish), scalp n=2
losers. Marginal but the only ETH SMC cell that didn't bleed in
round-4. Kept on ETH's roster at the production floor; no geometry
overrides until n>=15.
"""

from strategy.order_block import OrderBlockStrategy


class ETHOrderBlock(OrderBlockStrategy):

    name = "ETH Order Block"
