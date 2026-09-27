"""BTC support classes for roster strategies without a dedicated BTC
tuning file yet.

The operator's literal-files spec (2026-09-27): every strategy a symbol
trades lives in that symbol's package. The four evidence-tuned BTC
strategies have their own files (macd_momentum.py, donchian_breakout.py,
squeeze_breakout.py, adx_pullback.py). The remaining BTC-roster names
still trade BTC through the shared classes, listed here so the BTC
engine's class list matches BTC_ROSTER exactly. When one of these earns
its own evidence pass, it graduates to a real strategy/btc/<name>.py
file and moves out of this bridge.
"""

from strategy.breakout import BreakoutStrategy
from strategy.choch import CHOCHStrategy
from strategy.fvg import FVGStrategy
from strategy.liquidity_sweep import LiquiditySweepStrategy
from strategy.range import RangeStrategy
from strategy.vwap_reversion import VWAPReversionStrategy


class BTCBreakout(BreakoutStrategy):
    name = "BTC Breakout"


class BTCRange(RangeStrategy):
    name = "BTC Range"


class BTCLiquiditySweep(LiquiditySweepStrategy):
    name = "BTC Liquidity Sweep"


class BTCFVG(FVGStrategy):
    name = "BTC FVG"


class BTCCHOCH(CHOCHStrategy):
    name = "BTC CHOCH"


class BTCVWAPReversion(VWAPReversionStrategy):
    name = "BTC VWAP Reversion"
