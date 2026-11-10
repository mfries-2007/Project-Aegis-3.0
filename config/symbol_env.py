"""Per-symbol environment overrides for the frozen-cell configs.

WHY THIS EXISTS (2026-10-27 -- three frozen cells, one process)
---------------------------------------------------------------
The paper launch path historically carried ONE process-wide set of
AEGIS_* variables -- whichever cell the launch path was frozen for
(XRP D8). That is correct while a single symbol accrues. From
2026-10-27 all three frozen SWING cells are scanned by the same
process and their registered configs DIFFER:

    XRPUSD   conf>=80   allowlist LONDON,LONDON_NEWYORK,NEWYORK,
                        AFTER_HOURS          risk cap 0.005
    ETHUSD   conf>=80   allowlist LONDON,LONDON_NEWYORK,ASIA
                                                risk cap 0.004
    DOGEUSD  conf>=85   no session gate       legacy risk (no cap)

Reading only the global would silently score ETH under XRP's session
gate and DOGE at the wrong confidence floor -- the exact dead-seam
class the 2026-10-26 admission-gate repair was about.

THE RULE
--------
``symbol_env("AEGIS_X", symbol)`` returns ``AEGIS_X_<SYMBOL>`` when
that key EXISTS in the environment -- presence wins, not truthiness,
so an explicit empty value is how a cell declares "no gate" -- else
the process-global ``AEGIS_X``, else ``default``.

A caller with no per-symbol key in its environment behaves
byte-identically to before this module existed: the holdout and
forward-accrual tools set only globals (and actively strip
per-symbol keys), so every registered backtest keeps its frozen
semantics.
"""

from __future__ import annotations

import os


def symbol_env(name, symbol, default=""):
    """Resolve ``AEGIS_*`` with a ``_<SYMBOL>`` override taking precedence.

    ``symbol`` may be None/unknown -- then only the global (or
    ``default``) is consulted, which is the pre-2026-10-27 behaviour.
    """
    sym = str(symbol or "").strip().upper()
    if sym:
        specific = os.environ.get("%s_%s" % (name, sym))
        if specific is not None:
            return specific
    return os.environ.get(name, default)
