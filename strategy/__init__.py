"""
Strategy package.

Every strategy returns the normalized contract consumed by
``StrategyEngine``::

    {
        "valid": bool,
        "strategy": str,
        "side": "BUY" | "SELL" | None,
        "confidence": int,
        "reason": str,
    }
"""

from strategy.base_strategy import BaseStrategy
from strategy.breakout import BreakoutStrategy
from strategy.choch import CHOCHStrategy
from strategy.fvg import FVGStrategy
from strategy.liquidity_sweep import LiquiditySweepStrategy
from strategy.order_block import OrderBlockStrategy
from strategy.pullback import PullbackStrategy
from strategy.range import RangeStrategy
from strategy.strategy_engine import StrategyEngine
from strategy.trend_following import TrendFollowingStrategy


__all__ = [
    "BaseStrategy",
    "BreakoutStrategy",
    "CHOCHStrategy",
    "FVGStrategy",
    "LiquiditySweepStrategy",
    "OrderBlockStrategy",
    "PullbackStrategy",
    "RangeStrategy",
    "StrategyEngine",
    "TrendFollowingStrategy",
]