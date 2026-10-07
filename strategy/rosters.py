"""Per-symbol strategy rosters (strategy/btc, strategy/eth).

Each symbol package owns ONE thing: the ordered list of strategy names
that may trade that symbol. The strategy classes stay shared in
strategy/ — a symbol's roster selects them; config/strategy_config.py
still owns per-symbol confidence floors and parameter moulding.

A new symbol gets a package + roster module and one STRATEGY_CONFIG
entry; SOL/DOGE rosters are defined the same way when they activate.
"""

from strategy.btc.roster import BTC_ROSTER
from strategy.eth.roster import ETH_ROSTER
from strategy.xrp.roster import XRP_ROSTER

# Fallback for a symbol without its own package yet: the full default
# roster (config/strategy_config.DEFAULT_ENABLED_STRATEGIES) applies.
SYMBOL_ROSTERS = {
    "BTCUSD": BTC_ROSTER,
    "ETHUSD": ETH_ROSTER,
    "XRPUSD": XRP_ROSTER,
}

__all__ = ["BTC_ROSTER", "ETH_ROSTER", "SYMBOL_ROSTERS"]
