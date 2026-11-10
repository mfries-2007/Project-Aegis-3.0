"""Zero-registration strategy discovery.

WHY THIS FILE EXISTS
--------------------
Adding a strategy used to need three edits: the class file, an import +
list entry in strategy/registry.py, and an entry in
config/strategy_config.py's per-symbol tables. Two of those are pure
bookkeeping, and forgetting either one produces the worst possible
failure mode -- silence. A strategy that is written but missing from the
registry does not error; it just never fires, which reads identically to
"no edge" and has already cost this project a round of false conclusions
(see strategy/xrp/roster_files.py's header, 2026-10-04).

This module removes the registry edit. `discovered_classes(symbol)` scans
the symbol's packages and returns every BaseStrategy subclass it finds,
so a file dropped in strategy/xrp/ is available to the engine by its
`name` with no import to maintain.

Discipline that is NOT relaxed
------------------------------
- A class still has to define a unique `name`; classes are deduplicated
  by the BASE name (strategy.registry.base_strategy_name), so a shared
  class imported into a package module cannot sneak in beside the
  per-symbol subclass that already represents it.
- Discovery never ENABLES anything. registry.classes_for_symbol returns
  classes, and the engine still filters each one through
  config.is_strategy_enabled(). Enablement is strategy/workshop.py's job
  inside a backtest, and config/strategy_config.py's everywhere else.
- A module that fails to import is skipped, never fatal: one broken
  experiment must not take the live engine down with it.

Import cost is paid once per process (cached), and only for the symbol
whose classes are actually requested.
"""

from __future__ import annotations

import importlib
import pkgutil

# Symbol -> the packages that may contain its strategy definitions.
# XRP has four: the shared roster, the SWING pair, the SCALP set and the
# micro-reversion experiment. BTC and ETH were added with the research
# round (2026-11-09) so a new class in strategy/btc or strategy/eth needs
# no registry edit either -- the static lists stay authoritative for
# enablement, discovery only makes the class reachable by name.
SYMBOL_PACKAGES = {
    "BTCUSD": ("strategy.btc",),
    "ETHUSD": ("strategy.eth",),
    "XRPUSD": (
        "strategy.xrp",
        "strategy.xrp_swing",
        "strategy.xrp_scalp",
        "strategy.xrp_micro",
    ),
}

# Modules in those packages that are not strategy definitions.
# backtest_vectorized is a vectorised replay harness, not a strategy.
SKIP_MODULES = {"backtest_vectorized"}

_cache: dict[str, list] = {}


def _module_strategy_classes(module):
    """BaseStrategy subclasses DEFINED or re-exported by `module`.

    Classes DEFINED in `module` come first. That ordering is load-bearing,
    not cosmetic: a per-symbol file necessarily imports its shared base to
    subclass it (strategy/xrp/ou_kalman.py does `from strategy.btc.ou_kalman
    import BTCOUKalman`), which leaves the BTC class sitting in the XRP
    module's namespace. With the old unordered walk the imported base won
    the base-name dedupe below, so discovered_classes("XRPUSD") returned
    "BTC OU Kalman" and the tuned XRPOUKalman was unreachable -- the exact
    silent-no-edge failure this module exists to prevent (found 2026-11-09
    while registering ETHOUKalman).
    """

    from strategy.base_strategy import BaseStrategy

    local = []
    imported = []
    for value in list(vars(module).values()):
        if not isinstance(value, type):
            continue
        if value is BaseStrategy:
            continue
        try:
            if issubclass(value, BaseStrategy):
                if getattr(value, "__module__", None) == module.__name__:
                    local.append(value)
                else:
                    imported.append(value)
        except Exception:  # noqa: BLE001 - exotic metaclass, ignore it
            continue
    return local + imported


def discovered_classes(symbol):
    """Every strategy class found in `symbol`'s packages (cached list).

    Deduplicated by BASE name, first package wins, so package order is
    meaningful: a class defined in strategy/xrp/ beats a re-export of the
    same name from a deeper package.
    """

    upper = str(symbol or "").strip().upper()
    cached = _cache.get(upper)
    if cached is not None:
        return cached

    from strategy.registry import base_strategy_name

    classes = []
    covered = set()

    for package_name in SYMBOL_PACKAGES.get(upper, ()):
        try:
            package = importlib.import_module(package_name)
        except Exception:  # noqa: BLE001 - missing package is not fatal
            continue

        package_path = getattr(package, "__path__", None)
        if not package_path:
            continue

        for info in pkgutil.iter_modules(package_path):
            if info.ispkg or info.name.startswith("_"):
                continue
            if info.name in SKIP_MODULES:
                continue
            try:
                module = importlib.import_module(f"{package_name}.{info.name}")
            except Exception:  # noqa: BLE001 - one bad experiment only
                continue

            for cls in _module_strategy_classes(module):
                key = base_strategy_name(getattr(cls, "name", "") or "")
                if not key or key in covered:
                    continue
                covered.add(key)
                classes.append(cls)

    _cache[upper] = classes
    return classes


__all__ = ["SYMBOL_PACKAGES", "discovered_classes"]
