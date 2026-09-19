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


DEFAULT_ENABLED_STRATEGIES = [
    "Trend Following",
    "Breakout",
    "Range",
    "Liquidity Sweep",
    "FVG",
    "Pullback",
    "Order Block",
    "CHOCH",
    "VWAP Reversion",
    "ATR Squeeze",
]


STRATEGY_CONFIG = {
    "BTCUSD": {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        "min_confidence": {
            "Trend Following": 70,
            "Breakout": 70,
            "Range": 70,
            "Liquidity Sweep": 70,
            "FVG": 70,
            "Pullback": 70,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
            "ATR Squeeze": 70,
        },
    },
    "ETHUSD": {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        "min_confidence": {
            "Trend Following": 70,
            "Breakout": 70,
            "Range": 70,
            "Liquidity Sweep": 70,
            "FVG": 70,
            "Pullback": 70,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
            "ATR Squeeze": 70,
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
        "Trend Following": 0.90,
        "Pullback": 0.90,
        "Order Block": 0.90,
        "CHOCH": 0.90,
        "Breakout": 0.85,
        "Range": 0.95,
        "Liquidity Sweep": 0.95,
        "FVG": 1.00,
        "VWAP Reversion": 1.00,
        "ATR Squeeze": 1.00,
    },
    "TRENDING_BULL": {
        "Trend Following": 1.10,
        "Pullback": 1.08,
        "Order Block": 1.06,
        "CHOCH": 1.05,
        "Breakout": 1.04,
        "Range": 0.85,
        "Liquidity Sweep": 0.92,
        "FVG": 1.00,
        "VWAP Reversion": 0.85,
        "ATR Squeeze": 1.00,
    },
    "TRENDING_BEAR": {
        "Trend Following": 1.10,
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
        "Trend Following": 0.85,
        "Pullback": 0.90,
        "Order Block": 1.00,
        "CHOCH": 1.00,
        "VWAP Reversion": 1.08,
        "ATR Squeeze": 1.00,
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

    return {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        "min_confidence": {},
    }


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


def is_strategy_enabled(symbol, strategy_name):
    """Return True when ``strategy_name`` may trade ``symbol``.

    A strategy must pass both the static per-symbol config and the
    nightly memory's evidence-based pause gate. The force environment
    variable bypasses only the pause gate (never the static config).
    """

    config = get_symbol_config(symbol)
    enabled = config.get("enabled", [])

    if enabled and strategy_name not in enabled:
        return False

    force = os.environ.get(FORCE_ALL_STRATEGIES_ENV, "").strip().lower()
    if force not in ("", "0", "false"):
        return True

    return strategy_name not in _paused_strategies()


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