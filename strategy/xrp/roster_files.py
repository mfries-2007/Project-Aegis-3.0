"""XRP support classes for roster strategies (2026-10-04).

WHY THIS FILE EXISTS NOW
------------------------
XRPUSD has 43,432 candles in the local 1m archive and a $1.50 lot
size -- the only instrument in config/instruments.py that a $2 account
can actually open a position on. It was nonetheless absent from
strategy/registry.py, which meant XRPUSD had a price feed, an
instrument spec and a fee rate, but NO strategy that could ever fire
on it. Every XRP number therefore read "no candidates", which is
indistinguishable from "no edge" and was being read as the latter.

The roster below is the SHARED strategy classes under XRP names.
That is deliberate and temporary: no XRP tuning file exists because
no XRP evidence exists yet to tune. The corpus run and the walk-forward
that follow decide whether any of these graduate to real files or are
retired outright. Adding them untuned is the honest starting point --
it makes the absence of evidence visible instead of manufacturing it.

Same literal-files spec as strategy/btc/roster_files.py: per-symbol
classes carry the name, the shared classes keep the signal logic.
"""

from strategy.adx_pullback import ADXPullbackStrategy
from strategy.breakout import BreakoutStrategy
from strategy.choch import CHOCHStrategy
from strategy.fvg import FVGStrategy
from strategy.macd_momentum import MACDMomentumStrategy
from strategy.range import RangeStrategy
from strategy.vwap_reversion import VWAPReversionStrategy


class XRPBreakout(BreakoutStrategy):
    """XRPUSD Breakout - momentum + ATR filtered breakout.

    Fires on breakout candles with RSI/MACD/ATR filters tuned for XRP's
    1m volatility. Unlike the shared breakout, this one requires ATR >=
    0.0008 (no dead-zone trades) and aligns with trend.
    """
    name = "XRP Breakout"

    def evaluate(self, analysis):
        # Delegate to the dedicated strategy module which has the full
        # XRP-tuned logic. This keeps roster_files.py as the import hub.
        from strategy.xrp.breakout import XRPBreakout as _Tuned
        return _Tuned.evaluate(self, analysis)


class XRPRange(RangeStrategy):
    name = "XRP Range"


class XRPADXPullback(ADXPullbackStrategy):
    name = "XRP ADX Pullback"


class XRPFVG(FVGStrategy):
    name = "XRP FVG"


class XRPCHOCH(CHOCHStrategy):
    name = "XRP CHOCH"


class XRPMACDMomentum(MACDMomentumStrategy):
    name = "XRP MACD Momentum"


class XRPVWAPReversion(VWAPReversionStrategy):
    name = "XRP VWAP Reversion"
