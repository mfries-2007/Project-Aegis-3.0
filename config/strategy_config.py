"""
Strategy configuration layer.

Centralises which strategies are enabled per symbol, the minimum
confidence each strategy must clear, and the regime multipliers
applied by ``StrategyEngine``.

On top of the static config, the nightly learning memory can pause a
strategy: when its latest snapshot (data/learning/memory.json) lists a
strategy under "paused", that strategy stops generating live/paper
candidates until the evidence recovers. Backtests do not route through
``is_strategy_enabled`` and keep evaluating every strategy. Set
AEGIS_FORCE_ALL_STRATEGIES=1 to bypass the pause gate for research.
"""

import json
import os
from pathlib import Path

import learning.memory as memory_module
from learning.memory import load_memory


# 2026-09-20 evidence pass: Trend Following and ATR Squeeze retired
# (decision/strategy_gates.py verdicts); MACD Momentum (freqtrade port)
# and Donchian Breakout (turtle port) added as replacements.
# 2026-09-21: Squeeze Breakout (Bollinger compression port) and ADX
# Pullback (Wilder ADX continuation port) added as research candidates;
# the legacy roster is unchanged.
# 2026-09-25 verdict pass (fresh round, decision/strategy_gates.py):
# Pullback RETIRED (PF 0.47, WR 17.5%, n=57 — edge absent on sample;
# stays in the research tree, excluded from live candidates).
DEFAULT_ENABLED_STRATEGIES = [
    "MACD Momentum",
    "Donchian Breakout",
    "Squeeze Breakout",
    "ADX Pullback",
    "Breakout",
    "Range",
    "FVG",
    "Order Block",
    "CHOCH",
    "VWAP Reversion",
]

# 2026-10-02 round-8 verdict: Liquidity Sweep RETIRED from BTC and ETH
# (same standard as Pullback's 2026-09-25 retirement). Three rounds of
# evidence: BTC swing 0/5 twice, ETH swing 1/5, BTC scalp 0/1 —
# −19.65 cumulative with no green cell on either symbol. min_confidence
# entries are retained so a future repair round can re-enable it with
# fresh geometry without re-tuning from scratch.
RETIRED_STRATEGIES = [
    "Pullback",  # 2026-09-25: PF 0.47, WR 17.5%, n=57
    "Liquidity Sweep",  # 2026-10-02: −19.65 cumulative, zero green cells
]


STRATEGY_CONFIG = {
    "BTCUSD": {
        # BTC RSI Reversion: SCALP-only until first verdict (n>=20) —
        # the archetype is a scalp engine; swing evidence would be
        # diluted by holds the 1R target never intended.
        "enabled": list(DEFAULT_ENABLED_STRATEGIES)
        + [
            # RESEARCH PORT KEY FIX (round-8 autopsy, 2026-10-02): these
            # are keyed by the SHARED base names, matching the gate
            # lookups (base_strategy_name strips the per-symbol prefix
            # before is_strategy_enabled / get_min_confidence /
            # get_regime_multiplier run). The previous per-symbol keys
            # ("BTC RSI Reversion") never matched any gate lookup, so
            # the four reversion ports were silently DROPPED from every
            # backtest leg and paper tick — zero trades was a keying
            # bug, not weak signals.
            "RSI Reversion",
            "VWAP Band Scalp",
            "BB RSI Reversion",
            "Keltner Squeeze",
        ],
        "min_confidence": {
            "MACD Momentum": 70,
            "Donchian Breakout": 75,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
            # RSI Reversion (2026-09-29): Connors-style scalp reversion.
            # High-frequency archetype — score caps at 86 by design, so
            # the floor sits below trend strategies' floors on purpose.
            # First verdict needs n>=20 (round 7+); floor 64 keeps the
            # capitulation-scored entries while dropping bare extremes.
            "RSI Reversion": 64,
            "VWAP Band Scalp": 62,
            "BB RSI Reversion": 62,
            "Keltner Squeeze": 65,
        },
        # Round-5 verdict (2026-09-29): MACD Momentum PF 0.58 n=35 on
        # SWING (RETIRE per pre-registered gate) while PF 1.36 n=28 on
        # SCALP (PASS). First mode-scoped retirement: the mode flag
        # below lets MACD keep collecting scalp evidence.
        "mode_disabled": {
            "SWING": [
                "MACD Momentum",
                "RSI Reversion",
                "VWAP Band Scalp",
                "BB RSI Reversion",
                "Keltner Squeeze",
            ],
        },
    },
    "ETHUSD": {
        # 2026-09-27 verdict (overnight round, data/backtests/*_latest.json):
        # the 09-26 repair FAILED its pre-registered rule — MACD n=24 PF
        # 0.3358 and Donchian n=54 PF 0.5346 still bleed above n>15 even
        # at the raised floors (78/80), while ETH's own edge sits in
        # ADX Pullback (PF 1.94 scalp / 2.09 swing) and Squeeze Breakout
        # (4.59). Both are DISABLED on ETH; the retained min_confidence
        # entries below keep their tuning for a future re-enable.
        "enabled": [
            "Squeeze Breakout",
            "ADX Pullback",
            "Breakout",
            "Range",
            "FVG",
            "Order Block",
            "CHOCH",
            "VWAP Reversion",
            # ETH RSI Reversion (2026-09-29): the profit lever — ETH
            # overshot-then-snapped every structure stop-out in round 5,
            # so a fast reversion engine monetizes exactly that motion.
            "RSI Reversion",
            # 09-30 research ports: SCALP-only until first verdict.
            "VWAP Band Scalp",
            "BB RSI Reversion",
            "Keltner Squeeze",
        ],
        # Round-5 scalp verdict (2026-09-29): OB + LS went 0-for-13 on
        # ETH scalp, avgR = -1.00 — every trade hit its full stop.
        # Round-6 verdict (2026-09-30): OB swing printed its SECOND
        # consecutive sub-0.7 PF (0.83 -> 0.57, 0-for-7) — the repair
        # round it was granted confirmed the structural loss. Disabled
        # on SWING too; LS swing stays (n=4, still evidence-only).
        # ETH RSI Reversion: SCALP-only until first verdict, same rule
        # as the BTC mould.
        "mode_disabled": {
            "SCALP": ["Order Block", "Liquidity Sweep"],
            "SWING": [
                "RSI Reversion",
                "Order Block",
                "VWAP Band Scalp",
                "BB RSI Reversion",
                "Keltner Squeeze",
            ],
        },
        "min_confidence": {
            "MACD Momentum": 78,
            "Donchian Breakout": 80,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
            "RSI Reversion": 62,
            "VWAP Band Scalp": 62,
            "BB RSI Reversion": 62,
            "Keltner Squeeze": 65,
        },
        # Mould params removed with the 09-27 disable (the 09-26 mould
        # — MACD STOP_ATR 1.6/TP_R 2.5, Donchian CHANNEL_PERIOD 34/
        # STOP 2.0/TP 2.5 — did not save the cells; restore alongside
        # the min_confidence entries if either strategy re-enables).
    },
    # 2026-09-26: SOL/DOGE start with the BTC/ETH roster verbatim —
    # per-symbol evidence cells (strategy|regime|SYMBOL) accumulate from
    # round one, and the first verdict pass will set their own thresholds.
    "SOLUSD": {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        "min_confidence": {
            "MACD Momentum": 70,
            "Donchian Breakout": 75,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
        },
    },
    "DOGEUSD": {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        "min_confidence": {
            "MACD Momentum": 70,
            "Donchian Breakout": 75,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
        },
    },
}


REGIME_MULTIPLIERS = {
    "TRANSITION": {
        # 2026-09-18 (evening), evidence-based refinement of the uniform
        # 0.90 dampener: the BTC scalp backtest's 8 losses split
        # TREND-type strategies (7 losses, worst avg R) from mean-
        # reversion/structure types that hunt exactly the fading and
        # compression states TRANSITION contains. VWAP Reversion and
        # ATR Squeeze are new with no evidence either way — neutral 1.0
        # until their own trades exist.
        "MACD Momentum": 1.00,
        "Donchian Breakout": 1.00,
        "Squeeze Breakout": 0.85,
        "ADX Pullback": 0.90,
        "Pullback": 0.90,
        "Order Block": 0.90,
        "CHOCH": 0.90,
        "Breakout": 0.85,
        "Range": 0.95,
        "Liquidity Sweep": 0.95,
        "FVG": 1.00,
        "VWAP Reversion": 1.00,
    },
    "TRENDING_BULL": {
        "MACD Momentum": 1.10,
        "Donchian Breakout": 1.08,
        "Squeeze Breakout": 1.04,
        "ADX Pullback": 1.08,
        "Pullback": 1.08,
        "Order Block": 1.06,
        "CHOCH": 1.05,
        "Breakout": 1.04,
        "Range": 0.85,
        "Liquidity Sweep": 0.92,
        "FVG": 1.00,
        "VWAP Reversion": 0.85,
    },
    "TRENDING_BEAR": {
        "MACD Momentum": 1.10,
        "Donchian Breakout": 1.08,
        "Squeeze Breakout": 1.04,
        "ADX Pullback": 1.08,
        "Pullback": 1.08,
        "Order Block": 1.06,
        "CHOCH": 1.05,
        "Breakout": 1.04,
        "Range": 0.85,
        "Liquidity Sweep": 0.92,
        "FVG": 1.00,
    },
    "RANGING": {
        "Range": 1.10,
        "Liquidity Sweep": 1.08,
        "FVG": 1.04,
        "Breakout": 0.95,
        "MACD Momentum": 0.85,
        "Squeeze Breakout": 0.95,
        "ADX Pullback": 0.90,
        "Pullback": 0.90,
        "Order Block": 1.00,
        "CHOCH": 1.00,
        "VWAP Reversion": 1.08,
        "Donchian Breakout": 1.00,
        # RSI Reversion (2026-09-29): reversion IS the ranging regime's
        # native strategy — the boost mirrors Range's. VOLATILE maps to
        # TRANSITION in the analysis layer, where the 1.00 default is
        # neutral-until-evidence, matching the shared strategy's stance.
        "RSI Reversion": 1.10,
        # 09-30 reversion ports: same ranging-native boost as RSI
        # Reversion / Range — the engines only fire in RANGING/VOLATILE
        # anyway; the multiplier keeps their scored confidence in band.
        "VWAP Band Scalp": 1.10,
        "BB RSI Reversion": 1.10,
    },
}


def normalize_symbol(symbol):
    """Uppercase a symbol label, tolerating ``None``."""

    if not symbol:
        return None
    return str(symbol).strip().upper()


def get_symbol_config(symbol):
    """Return the configuration block for ``symbol``."""

    normalized = normalize_symbol(symbol)

    if normalized and normalized in STRATEGY_CONFIG:
        return STRATEGY_CONFIG[normalized]

    if normalized in _symbol_rosters():
        return {
            "enabled": list(_symbol_rosters()[normalized]),
            "min_confidence": {},
        }

    return {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        "min_confidence": {},
    }


def get_symbol_params(symbol):
    """Per-symbol strategy parameter overrides ("moulding").

    Returns {strategy_name: {param_name: value}}. A strategy whose name
    is absent trades its defaults. Values override class attributes of
    the strategy instance (see StrategyEngine.apply_params), so tuning
    a strategy for one symbol never forks the strategy code.
    """

    return get_symbol_config(symbol).get("params", {})


FORCE_ALL_STRATEGIES_ENV = "AEGIS_FORCE_ALL_STRATEGIES"


_pause_cache = {"key": None, "paused": set()}


def _paused_strategies():
    """Strategies paused by the latest nightly memory snapshot.

    mtime-cached: the paused set only changes when the nightly job
    rewrites memory.json, but this gate runs once per strategy per
    candle — uncached, that was ~23k disk reads in a single backtest
    (profiled 13s of a 146s run). The path is resolved through the
    learning.memory module so test monkeypatching keeps working.
    """

    path = memory_module.MEMORY_PATH
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        _pause_cache["key"] = None
        _pause_cache["paused"] = set()
        return set()

    if _pause_cache["key"] == key:
        return _pause_cache["paused"]

    snapshots = load_memory()
    paused = set(snapshots[-1].get("paused") or []) if snapshots else set()
    _pause_cache["key"] = key
    _pause_cache["paused"] = paused
    return paused


def is_strategy_enabled(symbol, strategy_name, trade_mode=None):
    """Return True when ``strategy_name`` may trade ``symbol``.

    A strategy must pass both the static per-symbol config and the
    nightly memory's evidence-based pause gate. The force environment
    variable bypasses only the pause gate (never the static config).

    ``trade_mode`` (SCALP/SWING) enables MODE-SCOPED retirements: round-5
    evidence (2026-09-29) showed MACD Momentum PF 0.58 on BTC swing while
    PASSING on BTC scalp (PF 1.36) — a per-symbol flag cannot express
    that, a per-mode one can.
    """

    config = get_symbol_config(symbol)
    enabled = config.get("enabled", [])

    if enabled and strategy_name not in enabled:
        return False

    mode_scoped = config.get("mode_disabled", {}).get(
        str(trade_mode or "").strip().upper(), []
    )
    if strategy_name in mode_scoped:
        return False

    force = os.environ.get(FORCE_ALL_STRATEGIES_ENV, "").strip().lower()
    if force not in ("", "0", "false"):
        return True

    return strategy_name not in _paused_strategies()


def _symbol_rosters():
    """Lazily resolved per-symbol rosters.

    Imported inside the function: strategy/__init__ pulls the engine,
    which imports this module — a module-level import would cycle.
    After the first call the lookup is a sys.modules hit.
    """
    from strategy.rosters import SYMBOL_ROSTERS

    return SYMBOL_ROSTERS


def enabled_roster(symbol):
    """The strategy names configured for ``symbol`` (display order).

    One owner for "which strategies does THIS symbol use" — sourced
    from the symbol's strategy package (strategy/btc, strategy/eth —
    see strategy/rosters.SYMBOL_ROSTERS), falling back to the default
    roster for symbols without their own package. The GUI's
    strategy-efficiency table lists exactly this roster for the
    selected symbol instead of whatever strategies happen to have
    closed trades in the store.
    """
    normalized = normalize_symbol(symbol)
    rosters = _symbol_rosters()
    if normalized in rosters:
        return list(rosters[normalized])
    config = get_symbol_config(symbol)
    return list(config.get("enabled") or DEFAULT_ENABLED_STRATEGIES)


def get_min_confidence(symbol, strategy_name, default=70):
    """Return the configured confidence threshold for a strategy."""

    config = get_symbol_config(symbol)
    thresholds = config.get("min_confidence", {})

    return thresholds.get(strategy_name, default)


def get_regime_multiplier(regime, strategy_name):
    """Return the regime-adaptive weight for a strategy."""

    regime = str(regime or "").strip().upper()

    # Vocabulary aliases: "RANGE" (legacy) and "CONSOLIDATION"
    # (decision/market_state.py's label for the ranging state) both
    # mean the same market state as "RANGING".
    if regime in ("RANGE", "CONSOLIDATION"):
        regime = "RANGING"

    table = REGIME_MULTIPLIERS.get(regime, {})

    return table.get(strategy_name, 1.0)