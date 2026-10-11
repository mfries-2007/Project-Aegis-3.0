"""Per-symbol strategy registry — the bridge between the literal
per-symbol strategy files (strategy/btc/*.py, strategy/eth/*.py) and
the shared engine.

One owner of "which CLASS trades which symbol". StrategyEngine asks
this module for a symbol's strategy instances; the efficiency table
displays the per-symbol `name` attributes (BTC MACD Momentum /
ETH ADX Pullback), making the split visible in the GUI and journal.

Editing a symbol's strategy = editing its file in that symbol's
package (the operator's literal-files spec, 2026-09-27). The shared
strategy/*.py classes keep the signal logic; per-symbol subclasses in
btc/ and eth/ carry the symbol's tuning and name. Roster names without
a dedicated tuning file yet come from each package's roster_files.py
bridge — they graduate to real files when evidence justifies tuning.
"""

from strategy.adx_pullback import ADXPullbackStrategy
from strategy.donchian_breakout import DonchianBreakoutStrategy
from strategy.macd_momentum import MACDMomentumStrategy
from strategy.order_block import OrderBlockStrategy
from strategy.squeeze_breakout import SqueezeBreakoutStrategy

from strategy.btc.adx_pullback import BTCADXPullback
from strategy.btc.bb_rsi_reversion import BTCBBRSIReversion
from strategy.btc.donchian_breakout import BTCDonchianBreakout
from strategy.btc.keltner_squeeze import BTCKeltnerSqueeze
from strategy.btc.macd_momentum import BTCMACDMomentum
from strategy.btc.rsi_reversion import BTCRSIReversion
from strategy.btc.roster_files import (
    BTCBreakout,
    BTCCHOCH,
    BTCFVG,
    BTCRange,
    BTCVWAPReversion,
)
from strategy.btc.squeeze_breakout import BTCSqueezeBreakout
from strategy.btc.vwap_band_scalp import BTCVWAPBandScalp
from strategy.eth.adx_pullback import ETHADXPullback
from strategy.eth.bb_rsi_reversion import ETHBBRSIReversion
from strategy.eth.keltner_squeeze import ETHKeltnerSqueeze
from strategy.eth.order_block import ETHOrderBlock
from strategy.eth.rsi_reversion import ETHRSIReversion
from strategy.eth.roster_files import (
    ETHBreakout,
    ETHCHOCH,
    ETHFVG,
    ETHRange,
    ETHVWAPReversion,
)
from strategy.eth.squeeze_breakout import ETHSqueezeBreakout
from strategy.eth.vwap_band_scalp import ETHVWAPBandScalp

from strategy.xrp.donchian import XRPDonchianBreakout
from strategy.xrp.order_block import XRPOrderBlock
from strategy.xrp.roster_files import (
    XRPBreakout,
    XRPRange,
    XRPADXPullback,
    XRPFVG,
    XRPCHOCH,
    XRPMACDMomentum,
    XRPVWAPReversion,
)
from strategy.xrp.momentum import XRPMomentum


# The ENGINE classes this symbol trades, in roster order. Each symbol's
# list matches its roster (strategy/btc/roster.py, strategy/eth/roster.py)
# one-to-one.
SYMBOL_STRATEGY_CLASSES = {
    "BTCUSD": [
        BTCMACDMomentum,
        BTCDonchianBreakout,
        BTCSqueezeBreakout,
        BTCADXPullback,
        BTCBreakout,
        BTCRange,
        BTCFVG,
        # Pullback retired 2026-09-26 (verdict: frequency reduction
        # insufficient) — not in BTC_ROSTER, not traded.
        # Liquidity Sweep retired 2026-10-02 (round-8: −19.65 cumulative,
        # zero green cells). Order Block keeps collecting on ETH only.
        BTCCHOCH,
        BTCVWAPReversion,
        BTCRSIReversion,
        # 09-30 research ports (SCALP-only, round-7 first evidence):
        BTCVWAPBandScalp,
        BTCBBRSIReversion,
        BTCKeltnerSqueeze,
    ],
    "XRPUSD": [
        XRPOrderBlock,
        XRPBreakout,
        XRPMomentum,
        # 2026-10-10: the measured Donchian (channel 34, wall 0.472%).
        # Sits in the roster so the engine legs can trade it; whether it
        # STAYS is the pre-registered gate's call, not this comment's.
        XRPDonchianBreakout,
        XRPFVG,
        XRPADXPullback,
        XRPCHOCH,
        XRPVWAPReversion,
        XRPMACDMomentum,
        XRPRange,
    ],
    "ETHUSD": [
        ETHSqueezeBreakout,
        ETHRSIReversion,
        ETHADXPullback,
        ETHBreakout,
        ETHRange,
        ETHFVG,
        ETHOrderBlock,
        ETHCHOCH,
        ETHVWAPReversion,
        # 09-30 research ports (SCALP-only, round-7 first evidence):
        ETHVWAPBandScalp,
        ETHBBRSIReversion,
        ETHKeltnerSqueeze,
    ],
}


def base_strategy_name(per_symbol_name):
    """'BTC Donchian Breakout' -> 'Donchian Breakout'.

    config/strategy_config.py's rosters, confidence floors, regime
    multipliers and learning-layer evidence tables are all keyed by the
    SHARED strategy names. The per-symbol classes share that logic, so
    every gate lookup goes through this translation. Prefix convention:
    '<SYMBOL> <Base name>'; a name with no recognized symbol prefix
    passes through unchanged.
    """
    name = str(per_symbol_name or "").strip()
    for symbol in ("BTC", "ETH", "SOL", "DOGE", "XRP"):
        prefix = f"{symbol} "
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def classes_for_symbol(symbol):
    """Strategy CLASS instances for a symbol (fresh instances —
    strategies are stateless between candles, but a shared mutable
    instance across symbols would break the per-symbol `name`).

    A symbol without its own package (SOL/DOGE until activated, or any
    new listing) falls back to the SHARED classes — the same fallback
    the shared engine lists, so an unmapped symbol never trades an
    empty roster."""
    upper = str(symbol or "").upper()
    classes = SYMBOL_STRATEGY_CLASSES.get(upper)
    if classes:
        return [cls() for cls in classes]
    from strategy.breakout import BreakoutStrategy
    from strategy.choch import CHOCHStrategy
    from strategy.fvg import FVGStrategy
    from strategy.liquidity_sweep import LiquiditySweepStrategy
    from strategy.pullback import PullbackStrategy
    from strategy.range import RangeStrategy
    from strategy.vwap_reversion import VWAPReversionStrategy
    from strategy.macd_momentum import MACDMomentumStrategy
    from strategy.donchian_breakout import DonchianBreakoutStrategy
    from strategy.squeeze_breakout import SqueezeBreakoutStrategy
    from strategy.adx_pullback import ADXPullbackStrategy
    from strategy.order_block import OrderBlockStrategy

    return [
        MACDMomentumStrategy(),
        DonchianBreakoutStrategy(),
        BreakoutStrategy(),
        RangeStrategy(),
        LiquiditySweepStrategy(),
        FVGStrategy(),
        PullbackStrategy(),
        OrderBlockStrategy(),
        CHOCHStrategy(),
        VWAPReversionStrategy(),
        SqueezeBreakoutStrategy(),
        ADXPullbackStrategy(),
    ]
