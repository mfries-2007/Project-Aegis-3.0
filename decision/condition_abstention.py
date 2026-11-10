"""Refuse to enter a market condition nobody has measured.

WHY THIS EXISTS
---------------
The roadmap's coverage rule (§3.3) is blunt and honest: a condition
with under 500 bars of history is marked UNTESTED, and a cell that has
an UNTESTED condition "may still ship, but it must abstain in that
condition". This module is that abstention.

The alternative it replaces is worse and is already on the record. On
2026-10-19 `docs/CONDITION_COVERAGE_2026_10_19.md` measured that
**VOLATILE has zero bars on XRPUSD, DOGEUSD, SOLUSD and ETHUSD**, and
**TRANSITION has zero bars on all five symbols** in 93k 1h bars and
300k 1m bars. So on the live roster a shock or a regime handover is a
market the engine has literally never been tested in — and until now
the only thing standing between that fact and a live order was luck.

Failing closed, and where
-------------------------
`evaluate()` refuses when the condition is UNTESTED. It also refuses
when the policy cannot be read at all: "we do not know whether this is
tested" is the one state that must never be allowed to trade, or the
gate degenerates into a gate that passes whenever the file is missing.

Two deliberate stand-downs, both because they make abstention *more*
honest, not less:

  * **Backtests are exempt.** A backtest is how a condition BECOMES
    tested. Refusing to trade VOLATILE in the walk-forward would make
    it UNTESTED forever — the gate would guarantee its own necessity.
  * **Collection mode is exempt.** `decision/collection_mode.py` exists
    to widen the funnel for labelled-row accrual. Abstaining there
    defeats the only mode whose job is to gather evidence in the
    markets the gates refuse.

Everything else — live, demo, shadow — abstains.

The condition label is the ENGINE's vocabulary (`market_intelligence`
regime + strength), not a second classifier, so the thing being gated
is the same thing the coverage report measured.
"""

from __future__ import annotations

import json

from core.paths import DATA_DIR

# Derived from data/reports/condition_coverage_*.json by
# tools/build_abstention_policy.py. Kept as its own artifact rather than
# read at import so a report regeneration does not silently change a
# live gate's behaviour mid-session: the gate reads ONE file, and that
# file is written by a tool that printed what it wrote.
ABSTENTION_POLICY_PATH = (
    DATA_DIR / "reports" / "condition_abstention_policy.json"
)

# §3.3's own number.
MIN_BARS_PER_CONDITION = 500

# The roadmap's six conditions, in its order. Pinned equal to the
# coverage labeller's tuple by tests/test_condition_abstention.py so the
# gate and the report it reads cannot drift apart.
CONDITIONS = (
    "TRENDING_BULL",
    "TRENDING_BEAR",
    "RANGING_LOW_VOL",
    "RANGING_HIGH_VOL",
    "VOLATILE",
    "TRANSITION",
)

_POLICY_CACHE = {"mtime": None, "policy": None}


def _load_policy():
    """The measured-coverage table, cached on mtime. None when absent."""
    try:
        stat = ABSTENTION_POLICY_PATH.stat()
    except OSError:
        _POLICY_CACHE["mtime"] = None
        _POLICY_CACHE["policy"] = None
        return None
    mtime = stat.st_mtime_ns
    if _POLICY_CACHE["mtime"] == mtime:
        return _POLICY_CACHE["policy"]
    try:
        policy = json.loads(
            ABSTENTION_POLICY_PATH.read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        policy = None
    _POLICY_CACHE["mtime"] = mtime
    _POLICY_CACHE["policy"] = policy
    return policy


def _reset_cache():
    """Test hook: forget the cached policy."""
    _POLICY_CACHE["mtime"] = None
    _POLICY_CACHE["policy"] = None


def condition_for(analysis):
    """The engine's own condition label for one decision.

    Deliberately derived from `market_intelligence` (regime + strength),
    which is what the coverage report labels bars with. A second
    classifier here would mean gating on a condition the corpus did not
    actually measure — the exact failure B2 exists to prevent.
    """
    data = analysis or {}
    regime = str(data.get("regime") or "").upper()
    strength = str(data.get("strength") or "").upper()
    volatility = str(data.get("volatility") or "").upper()

    if regime in ("TRENDING_BULL",):
        return "TRENDING_BULL"
    if regime in ("TRENDING_BEAR",):
        return "TRENDING_BEAR"
    if regime in ("VOLATILE",):
        return "VOLATILE"
    if regime in ("RANGING", "RANGE"):
        # The engine cannot produce "ranging high vol" on its own: HIGH
        # volatility becomes VOLATILE first (documented in
        # tools/condition_coverage.py). Mirror that mapping so the gate
        # and the coverage report agree on what a bar was labelled.
        return "RANGING_HIGH_VOL" if volatility == "HIGH" else "RANGING_LOW_VOL"
    # UNKNOWN, or anything unrecognised, is the transition bucket — the
    # same fall-through the coverage labeller takes.
    if regime in ("TRENDING",) and strength not in ("STRONG", "MODERATE"):
        return "TRANSITION"
    return "TRANSITION"


def evaluate(symbol, analysis, *, backtest=False, collecting=False):
    """(allowed, reason) for entering this symbol in this condition.

    Fail-closed: any missing input refuses. `allowed` is the only thing
    a caller may act on; `reason` is for the funnel and the log.
    """
    if backtest or collecting:
        return True, "abstention stands down (measurement mode)"

    sym = str(symbol or "").strip().upper()
    if not sym:
        return False, "no symbol: condition coverage unknown"

    policy = _load_policy()
    if not policy:
        return False, (
            "no abstention policy on disk: coverage for this cell has "
            "never been measured, so entering would be pretending"
        )

    cells = policy.get("cells") or {}
    cell = cells.get(sym)
    if not isinstance(cell, dict):
        return False, (
            f"{sym} has no measured coverage in the abstention policy"
        )

    condition = condition_for(analysis)
    entry = cell.get(condition)
    if not isinstance(entry, dict):
        return False, (
            f"condition {condition} is absent from {sym}'s policy — "
            "unknown, not tested"
        )

    if not entry.get("tested", False):
        bars = entry.get("bars", 0)
        return False, (
            f"ABSTAIN {condition}: {sym} has {bars} bars, below the "
            f"{MIN_BARS_PER_CONDITION}-bar floor — this market was never "
            "measured"
        )

    return True, f"{condition} tested ({entry.get('bars')} bars)"


def is_untested(symbol, condition):
    """Whether one (symbol, condition) pair is below the coverage bar."""
    policy = _load_policy()
    if not policy:
        return True
    entry = ((policy.get("cells") or {}).get(str(symbol or "").upper())
             or {}).get(condition)
    if not isinstance(entry, dict):
        return True
    return not entry.get("tested", False)


__all__ = [
    "ABSTENTION_POLICY_PATH",
    "CONDITIONS",
    "MIN_BARS_PER_CONDITION",
    "condition_for",
    "evaluate",
    "is_untested",
]
