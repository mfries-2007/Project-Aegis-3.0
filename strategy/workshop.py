"""Workshop roster -- the ONE place to add a new strategy for a backtest.

TWO STEPS, NO OTHER EDITS
-------------------------
1. Put the strategy class in its symbol package. A subclass of a shared
   strategy is usually enough -- `name` is what everything keys off:

       # strategy/xrp/my_edge.py
       from strategy.vwap_reversion import VWAPReversionStrategy

       class XRPMyEdge(VWAPReversionStrategy):
           name = "XRP My Edge"

2. Add that name here:

       WORKSHOP = {"XRPUSD": ["My Edge"]}

Then run the leg's launcher as usual:

    ./.venv/Scripts/python.exe -X utf8 \\
        -m backtesting.backtest_launcher.launch_xrp_swing_1m_30d

There is no registry edit and no config edit. The class is found by
strategy/discovery.py, and enablement for a backtest comes from this
file.

WHY IT IS A SEPARATE LIST
-------------------------
Enablement for the LIVE book lives in config/strategy_config.py, and it
is deliberately not touched by this file: `backtesting/backtest_runner.py`
marks a process as a backtest (AEGIS_BACKTEST_ACTIVE=1) and only such a
process reads WORKSHOP. An experiment listed here can therefore never
place a real order -- it still has to be promoted into the config tables
to trade, which is the point of keeping the two apart.

The name may be written with or without the symbol prefix ("My Edge" or
"XRP My Edge"): both match, because lookups normalise through
strategy.registry.base_strategy_name. Write base names for consistency
with the config tables, which are all keyed that way.

THINGS TO KNOW WHEN AN ENTRY DOES NOT FIRE
------------------------------------------
- Confidence floor: a name with no entry in the symbol's min_confidence
  table gets the DEFAULT floor of 70 (config.get_min_confidence). If the
  strategy fires rarely, that default is usually why -- add
  "My Edge": 55 to "XRPUSD" -> "min_confidence" in
  config/strategy_config.py.
- Retirements still win: a name listed under the symbol's mode_disabled
  for the mode being backtested stays disabled even if it is listed
  here.
- The nightly pause gate still wins as well. A strategy the memory
  snapshot has paused stays paused; that is existing evidence talking,
  not this file.
- The class must actually be in a package listed in
  strategy/discovery.SYMBOL_PACKAGES. A file dropped somewhere else is
  invisible, by design.
"""

from __future__ import annotations

# symbol -> strategy BASE names to enable inside backtests only.
# Empty by default: nothing is enabled that was not enabled before.
WORKSHOP: dict[str, list] = {
    "XRPUSD": [],
}


def workshop_names(symbol):
    """Base names the workshop enables for `symbol` (empty set when none)."""

    upper = str(symbol or "").strip().upper()
    names = WORKSHOP.get(upper) or ()
    if not names:
        return set()

    from strategy.registry import base_strategy_name

    return {base_strategy_name(name) for name in names if str(name).strip()}


__all__ = ["WORKSHOP", "workshop_names"]
