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
from strategy.donchian_breakout import DonchianBreakoutStrategy
from strategy.fvg import FVGStrategy
from strategy.liquidity_sweep import LiquiditySweepStrategy
from strategy.macd_momentum import MACDMomentumStrategy
from strategy.order_block import OrderBlockStrategy
from strategy.pullback import PullbackStrategy
from strategy.range import RangeStrategy
from strategy.squeeze_breakout import SqueezeBreakoutStrategy
from strategy.adx_pullback import ADXPullbackStrategy
from strategy.strategy_engine import StrategyEngine


__all__ = [
    "BaseStrategy",
    "BreakoutStrategy",
    "CHOCHStrategy",
    "DonchianBreakoutStrategy",
    "FVGStrategy",
    "LiquiditySweepStrategy",
    "MACDMomentumStrategy",
    "OrderBlockStrategy",
    "PullbackStrategy",
    "RangeStrategy",
    "SqueezeBreakoutStrategy",
    "ADXPullbackStrategy",
    "StrategyEngine",
]