"""
Strategy configuration layer.

Centralises which strategies are enabled per symbol, the minimum
confidence each strategy must clear, and the regime multipliers
applied by ``StrategyEngine``.
"""


DEFAULT_ENABLED_STRATEGIES = [
    "Trend Following",
    "Breakout",
    "Range",
    "Liquidity Sweep",
    "FVG",
    "Pullback",
    "Order Block",
    "CHOCH",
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
        },
    },
}


REGIME_MULTIPLIERS = {
    "TRENDING_BULL": {
        "Trend Following": 1.10,
        "Pullback": 1.08,
        "Order Block": 1.06,
        "CHOCH": 1.05,
        "Breakout": 1.04,
        "Range": 0.85,
        "Liquidity Sweep": 0.92,
        "FVG": 1.00,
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


def is_strategy_enabled(symbol, strategy_name):
    """Return True when ``strategy_name`` is enabled for ``symbol``."""

    config = get_symbol_config(symbol)
    enabled = config.get("enabled", [])

    if not enabled:
        return True

    return strategy_name in enabled


def get_min_confidence(symbol, strategy_name, default=70):
    """Return the configured confidence threshold for a strategy."""

    config = get_symbol_config(symbol)
    thresholds = config.get("min_confidence", {})

    return thresholds.get(strategy_name, default)


def get_regime_multiplier(regime, strategy_name):
    """Return the regime-adaptive weight for a strategy."""

    regime = str(regime or "").strip().upper()

    if regime == "RANGE":
        regime = "RANGING"

    table = REGIME_MULTIPLIERS.get(regime, {})

    return table.get(strategy_name, 1.0)