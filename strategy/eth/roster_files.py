"""ETH support classes for roster strategies without a dedicated ETH
tuning file yet.

The operator's literal-files spec (2026-09-27): every strategy a symbol
trades lives in that symbol's package. The three evidence-tuned ETH
strategies have their own files (adx_pullback.py, squeeze_breakout.py,
order_block.py). The remaining ETH-roster names still trade ETH through
the shared classes, listed here so the ETH engine's class list matches
ETH_ROSTER exactly. When one of these earns its own evidence pass, it
graduates to a real strategy/eth/<name>.py file and moves out of this
bridge.
"""

from strategy.breakout import BreakoutStrategy
from strategy.choch import CHOCHStrategy
from strategy.fvg import FVGStrategy
from strategy.liquidity_sweep import LiquiditySweepStrategy
from strategy.range import RangeStrategy
from strategy.vwap_reversion import VWAPReversionStrategy


class ETHBreakout(BreakoutStrategy):
    name = "ETH Breakout"


class ETHRange(RangeStrategy):
    name = "ETH Range"


class ETHLiquiditySweep(LiquiditySweepStrategy):
    name = "ETH Liquidity Sweep"


class ETHFVG(FVGStrategy):
    name = "ETH FVG"


class ETHCHOCH(CHOCHStrategy):
    name = "ETH CHOCH"


class ETHVWAPReversion(VWAPReversionStrategy):
    name = "ETH VWAP Reversion"
