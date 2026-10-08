"""
Regime-conditional position sizing — risk that adapts to measured volatility.

THE PROBLEM (2026-10-04, item [3] of
docs/IMPLEMENTATION_PLAN_2026_10_04.md)
----------------------------------------------------------
`decision/risk/position_size.py` takes a FIXED `risk_percent` (default 0.01).
That treats a 2% stop in a quiet hour exactly like a 2% stop in a violent
one, which is wrong in a measurable way: the *number of times price can
traverse that distance before the next bar* scales with volatility. A stop
3x wider than usual is not equally likely to be hit in a 3x more volatile
tape — so a fixed risk fraction concentrates risk exactly when volatility
spikes.

WHAT MAKES IT NOT A SILENT RE-WEIGHTING
---------------------------------------
Two properties, both tested, both required:

1. **At the symbol's own baseline volatility the multiplier is exactly
   1.0.** So on a market behaving normally this module is a NO-OP and
   reproduces the fixed-fraction result exactly. A sizing model that
   quietly changes every historical backtest is not a sizing model, it is
   a behaviour change wearing one.

2. **Relative, not absolute.** The ratio is current volatility to that
   symbol's OWN baseline. BTC at 0.03% and DOGE at 0.3% are different
   regimes at the same absolute number; without a per-symbol baseline the
   model would be reading symbol identity and would shrink every DOGE
   trade relative to every BTC trade for reasons unrelated to risk.

VOL-TARGETING, WITH THE EXPONENT VISIBLE
----------------------------------------
The multiplier is ``ratio ** -VOL_EXPONENT``. The standard vol-target
relation is ``1 / ratio``, i.e. exponent 1.0, which makes risk
proportional to 1/vol. The exponent is a NAMED CONSTANT rather than a
literal buried in the arithmetic, because it is the single most
consequential choice here: changing it changes every result silently, and
a reviewer should be able to see what was assumed without reading code.

THE FLOOR IS NAMED AND BOUNDED
------------------------------
`MIN_MULTIPLIER` stops a volatility spike from shrinking size to zero,
which would silently convert the strategy into "do not trade" — a
behaviour change disguised as a sizing rule. `MAX_MULTIPLIER` stops a
dead-flat tape from inflating size above the operator's stated risk,
which is the opposite of what "risk 1%" means.
"""

from __future__ import annotations

import math

# The textbook vol-target exponent. Named so the choice is visible.
VOL_EXPONENT = 1.0

# Never shrink below this fraction of the fixed-risk size.
#
# A floor matters because without it, a 100x volatility spike implies a
# 0.01x multiplier, i.e. "trade nothing" — which is a strategy decision
# wearing a sizing costume.
MIN_MULTIPLIER = 0.25

# Never grow beyond this.
MAX_MULTIPLIER = 2.0

# Ratios beyond this are clamped directly rather than exponentiated, so a
# division blow-up cannot produce an infinity that silently floors anyway.
MAX_RATIO = 50.0


def volatility_ratio(current_volatility, baseline_volatility):
    """current / baseline, or None when it cannot be computed.

    Returns None rather than 1.0 when either input is unusable, because
    defaulting to "no change" would hide the fact that the conditioning
    variable was never available — the same unknown-vs-default discipline
    applied to PM-3's threshold and to the borrow rate.
    """
    try:
        current = float(current_volatility)
        baseline = float(baseline_volatility)
    except (TypeError, ValueError):
        return None
    if not (current == current) or not (baseline == baseline):
        return None
    if baseline <= 0 or current <= 0:
        return None
    return current / baseline


def regime_multiplier(current_volatility, baseline_volatility,
                      exponent=VOL_EXPONENT):
    """Size multiplier from measured vs baseline volatility.

    Exactly 1.0 when current == baseline. Bounded by MIN_MULTIPLIER and
    MAX_MULTIPLIER.

    Returns a dict so the arithmetic is inspectable in a ledger — a bare
    float would make a P&L difference unattributable between "sizing got
    smaller" and "fewer trades were taken".
    """
    ratio = volatility_ratio(current_volatility, baseline_volatility)
    out = {
        "multiplier": 1.0,
        "ratio": ratio,
        "current_volatility": None,
        "baseline_volatility": None,
        "exponent": exponent,
        "clamped": False,
        "reason": None,
    }
    try:
        out["current_volatility"] = float(current_volatility)
        out["baseline_volatility"] = float(baseline_volatility)
    except (TypeError, ValueError):
        pass

    if ratio is None:
        # Unusable conditioning variable -> report the NO-OP explicitly.
        # A silent 1.0 here would look identical to "volatility is exactly
        # at baseline", which is a different claim entirely.
        out["reason"] = "volatility_unavailable_no_op"
        return out

    if ratio >= MAX_RATIO:
        out["multiplier"] = MIN_MULTIPLIER
        out["clamped"] = True
        out["reason"] = "ratio_above_cap"
        return out
    if ratio <= (1.0 / MAX_RATIO):
        out["multiplier"] = MAX_MULTIPLIER
        out["clamped"] = True
        out["reason"] = "ratio_below_floor"
        return out

    raw = ratio ** (-float(exponent))
    bounded = min(MAX_MULTIPLIER, max(MIN_MULTIPLIER, raw))
    out["multiplier"] = float(bounded)
    if bounded != raw:
        out["clamped"] = True
        out["reason"] = "clamped_to_bounds"
    return out


def conditional_risk_percent(base_risk_percent, current_volatility,
                             baseline_volatility, exponent=VOL_EXPONENT):
    """The risk fraction to actually use, plus the full audit trail."""
    try:
        base = float(base_risk_percent)
    except (TypeError, ValueError):
        return {
            "risk_percent": None, "base_risk_percent": None,
            "reason": "bad_base_risk",
        }
    detail = regime_multiplier(current_volatility, baseline_volatility,
                               exponent)
    return {
        "risk_percent": base * detail["multiplier"],
        "base_risk_percent": base,
        "multiplier": detail["multiplier"],
        "ratio": detail["ratio"],
        "clamped": detail["clamped"],
        "exponent": detail["exponent"],
        "reason": detail["reason"],
    }