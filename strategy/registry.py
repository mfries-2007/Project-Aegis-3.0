"""Per-symbol strategy registry â€” the bridge between the literal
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
bridge â€” they graduate to real files when evidence justifies tuning.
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

from strategy.xrp.bb_rsi_reversion import XRPBBRSIReversion
from strategy.xrp.donchian import XRPDonchianBreakout
from strategy.xrp.order_block import XRPOrderBlock
from strategy.xrp.rsi_reversion import XRPRSIReversion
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
from strategy.xrp_scalp.xrp_scalp import XRPScalpStrategy
# 2026-11-03 XRP SWING focus: one symbol, one mode, two strategies.
from strategy.xrp_swing.range_fade import XRPSwingRangeReversion
from strategy.xrp_swing.vwap_stretch import XRPSwingVWAPReversion
from strategy.xrp_scalp.channel_breakout import XRPChannelBreakout
from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.momentum_breakout_scalper import MomentumBreakoutScalper
from strategy.xrp_micro.micro_reversion import XRPMicroReversion
from strategy.doge.rsi_reversion import DOGERSIReversion
from strategy.doge.squeeze_breakout import DOGESqueezeBreakout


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
        # insufficient) â€” not in BTC_ROSTER, not traded.
        # Liquidity Sweep retired 2026-10-02 (round-8: âˆ’19.65 cumulative,
        # zero green cells). Order Block keeps collecting on ETH only.
        BTCCHOCH,
        BTCVWAPReversion,
        BTCRSIReversion,
        # 09-30 research ports (SCALP-only, round-7 first evidence):
        BTCVWAPBandScalp,
        BTCBBRSIReversion,
        BTCKeltnerSqueeze,
        # 2026-11-03 Momentum Breakout Scalper
        MomentumBreakoutScalper,
    ],
    "XRPUSD": [
        XRPOrderBlock,
        XRPBreakout,
        # 2026-11-07: restored. config/strategy_config.py has enabled
        # "Momentum" (floor 60) on XRPUSD and mode-disables it on SCALP
        # only -- i.e. it is meant to run in SWING. The 11-03 roster
        # rewrite dropped the class from this list without dropping the
        # config entry, so the gate said yes and no class was ever
        # constructed: enabled, unreachable, and silent. The roster file
        # (strategy/xrp/roster.py) lists it third for the same reason.
        XRPMomentum,
        # 2026-10-10: the measured Donchian (channel 34, wall 0.472%).
        # Sits in the roster so the engine legs can trade it; whether it
        # STAYS is the pre-registered gate's call, not this comment's.
        XRPDonchianBreakout,
        XRPScalpStrategy,
        XRPChannelBreakout,
        XRPFVG,
        XRPADXPullback,
        XRPCHOCH,
        XRPVWAPReversion,
        XRPMACDMomentum,
        XRPRange,
        # 2026-11-01 reversion port: the XRP roster was trend-only, and a
        # trend roster cannot produce 75% WR at any honest geometry. These
        # two are the Connors RSI(2) and Bollinger+RSI engines the other
        # symbols already traded. Sits in the registry so a round can name
        # them; whether they STAY is the ladder's call.
        XRPRSIReversion,
        XRPBBRSIReversion,
        # 2026-11-03 XRP SWING pair. Registered here so the engine can name
        # them; the config gate keeps them SWING-only.
        XRPSwingVWAPReversion,
        XRPSwingRangeReversion,
        # 2026-11-03 XRPQS: Kalman + Black-Scholes + Merton jump-diffusion
        # scalp strategy. High-selectivity, 75%+ WR target, Merton jump
        # overlay as the risk layer. Sits in the roster so a round can
        # name it; whether it STAYS is the pre-registered gate's call.
        XRPQuantumScalper,
        # 2026-11-03 XRP Trend Scalper: momentum continuation variant of
        # XRPQS. Same Kalman + BS + Merton infrastructure, but trend-following
        # direction instead of mean reversion. Works on trending symbols
        # (ETH, DOGE, XRP in volatile regimes).
        XRPTrendScalper,
        # 2026-11-03 Momentum Breakout Scalper: breakout continuation with
        # tiny targets (0.3%) and wide stops (1.0%) for 80%+ win rate.
        MomentumBreakoutScalper,
        # 2026-11-04 XRP MICRO: from-scratch 1m/5m reversion book, mode-
        # gated to MICRO. Registered so a round can name it, but it is
        # NOT enabled: measured on 415 days it failed its held-out window
        # at every one of 24 selectivity settings (best in-sample
        # +0.062%/trade, held out -0.043%). See
        # data/reports/xrp_micro_viability_20261104.md before turning it on.
        XRPMicroReversion,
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
        # 2026-11-03 XRP Trend Scalper: momentum continuation on ETH
        XRPTrendScalper,
        # 2026-11-03 Momentum Breakout Scalper
        MomentumBreakoutScalper,
    ],
    "DOGEUSD": [
        # 2026-11-11 the measured 5m RSI book: 456 trades, 5.11/day, WR 40.4%,
        # net +11.619, PF 1.17, fees 47.5% of gross, both halves positive.
        # The module docstring carries the stretch curve and the rejections.
        # Registered so the engine can trade it; whether that is correct is
        # the pre-registered gate's call, not this comment's.
        DOGERSIReversion,
        # 2026-11-12 DOGE squeeze book: 15m bars, 0.944% target, RR 1.25.
        # 64 trades, 0.73/day, WR 54.7%, +17.015 on a $30 book, PF 1.39,
        # both halves positive. Measured on the same bars and geometry as
        # ETH's (PF 1.29) with XRP (0.84) and PAXG (0.93) failing next to it.
        DOGESqueezeBreakout,
        # 2026-11-03 XRP Trend Scalper: momentum continuation on DOGE
        # (100-coin lots, hyperactive scalping candidate).
        XRPTrendScalper,
        # 2026-11-03 Momentum Breakout Scalper
        MomentumBreakoutScalper,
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


def _discovered_instances(upper, known_classes):
    """Classes found by name in the symbol's packages, minus the known ones.

    The static lists above stay the source of truth for the strategies
    this project has chosen; discovery only ADDS classes a developer
    dropped into a package file (see strategy/discovery.py). Dedup is by
    base name, so a shared class re-exported inside a package cannot
    appear beside the per-symbol subclass that already represents it.
    """

    try:
        from strategy.discovery import discovered_classes

        found = discovered_classes(upper)
    except Exception:  # noqa: BLE001 - discovery must never break the engine
        return []

    covered = {
        base_strategy_name(getattr(cls, "name", "") or "")
        for cls in known_classes
    }
    extras = []
    for cls in found:
        key = base_strategy_name(getattr(cls, "name", "") or "")
        if not key or key in covered:
            continue
        covered.add(key)
        extras.append(cls())
    return extras


def classes_for_symbol(symbol):
    """Strategy CLASS instances for a symbol (fresh instances â€”
    strategies are stateless between candles, but a shared mutable
    instance across symbols would break the per-symbol `name`).

    A symbol without its own package (SOL/DOGE until activated, or any
    new listing) falls back to the SHARED classes â€” the same fallback
    the shared engine lists, so an unmapped symbol never trades an
    empty roster."""
    upper = str(symbol or "").upper()
    classes = SYMBOL_STRATEGY_CLASSES.get(upper)
    if classes:
        return [cls() for cls in classes] + _discovered_instances(upper, classes)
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

    shared = [
        MACDMomentumStrategy,
        DonchianBreakoutStrategy,
        BreakoutStrategy,
        RangeStrategy,
        LiquiditySweepStrategy,
        FVGStrategy,
        PullbackStrategy,
        OrderBlockStrategy,
        CHOCHStrategy,
        VWAPReversionStrategy,
        SqueezeBreakoutStrategy,
        ADXPullbackStrategy,
        MomentumBreakoutScalper,
    ]

    return [cls() for cls in shared] + _discovered_instances(upper, shared)
