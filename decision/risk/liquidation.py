"""Liquidation proximity — the risk that matters at high leverage.

WHY THIS MODULE EXISTS
----------------------
AEGIS had no liquidation model anywhere. That is survivable at 5x and
fatal at 150x: at high leverage the LIQUIDATION PRICE, not the stop,
is the real exit, and it is invisible until it takes the whole account.

Isolated-margin perpetuals liquidate when

    equity(P) = qty*(P - entry)*direction + initial_margin
                - maintenance_margin  ==  0

which solves to, for a LONG:

    P_liq = entry * (1 - 1/L + MMR)

and symmetrically for a SHORT:

    P_liq = entry * (1 + 1/L - MMR)

The distance to liquidation is therefore entry * (1/L - MMR), and
that is the number every entry decision has to be measured against.

THE ARITHMETIC THAT MATTERS
---------------------------
At 150x, 1/L is 0.667%. Subtract a typical 0.5% maintenance margin
and the liquidation distance is about 0.17% — while AEGIS's scalp stop
sits at 0.48%. **The stop would never fire: the position is liquidated
first.** That is not a tuning problem, it is arithmetic, and no amount
of signal quality fixes it.

So the rule this module enforces is simple and absolute:

    the stop MUST be comfortably inside the liquidation price

with an explicit buffer, not a rounding margin.

MAINTENANCE MARGIN IS NOT GUESSED
---------------------------------
Delta publishes a tiered maintenance-margin schedule that depends on
position size and tier, and this module does NOT have a verified copy
of it. Rather than invent a number and present it as fact, the rate is
a REQUIRED argument with a conservative default, and
`verify_margin_rate_note()` exists so the value is visibly flagged as
unverified until someone checks it against the live spec.

Using a rate that is too LOW makes the system look safer than it is;
that is the dangerous direction, which is why the default is
deliberately generous.
"""

from __future__ import annotations

import os

# Conservative default ONLY. Must be replaced with the tier actually
# applied to your position size; see verify_margin_rate_note().
DEFAULT_MMR = 0.0075

MMR_ENV = "AEGIS_MAINTENANCE_MARGIN"

# A stop this many multiples of its own distance inside the
# liquidation price. 1.5x means: if liquidation is 1.0% away, the stop
# must be at least 1.5% away. Deliberately generous — at 150x the
# buffer is what survives a gap through the stop.
SAFETY_BUFFER = 1.5


def maintenance_margin_rate(explicit=None):
    """The MMR to model with, preferring an explicit value."""
    if explicit is not None:
        return float(explicit)
    raw = os.environ.get(MMR_ENV, "").strip()
    if raw:
        try:
            value = float(raw)
            if 0 < value < 0.5:
                return value
        except ValueError:
            pass
    return DEFAULT_MMR


def verify_margin_rate_note(explicit=None):
    """True when the MMR looks configured rather than defaulted."""
    rate = maintenance_margin_rate(explicit)
    if explicit is not None:
        return True
    raw = os.environ.get(MMR_ENV, "").strip()
    if raw:
        try:
            return 0 < float(raw) < 0.5
        except ValueError:
            return False
    return False


def liquidation_price(side, entry, leverage, mmr=None):
    """Exchange liquidation price for an isolated-margin position.

    Assumes the FULL position value carries the maintenance margin,
    which is the conservative direction for LONGs and the optimistic
    one for SHORTs — for a short, fees and maintenance are charged on
    the same notional, so a small over-estimate of MMR understates the
    distance. `safe_leverage_for_stop` below is where that asymmetry
    actually bites, and it errs toward refusing leverage.
    """
    entry = float(entry)
    leverage = float(leverage)
    if entry <= 0 or leverage < 1:
        return None
    rate = maintenance_margin_rate(mmr)
    move = (1.0 / leverage - rate)
    if move <= 0:
        # At or beyond the point where initial margin no longer covers
        # maintenance: liquidated at entry, whatever the price.
        return entry if str(side).upper() == "BUY" else entry
    factor = 1.0 - move if str(side).upper() == "BUY" else 1.0 + move
    return entry * factor


def liquidation_distance_fraction(leverage, mmr=None):
    """Liquidation distance as a fraction of entry price (positive)."""
    leverage = float(leverage)
    if leverage < 1:
        return None
    rate = maintenance_margin_rate(mmr)
    move = (1.0 / leverage - rate)
    return move if move > 0 else 0.0


def safe_leverage_for_stop(stop_fraction, mmr=None):
    """Highest leverage whose liquidation sits outside a given stop.

    Solves  entry*(1/L - MMR) > stop_fraction*entry*buffer  for L:

        1/L > MMR + stop_fraction*buffer
        L   < 1 / (MMR + stop_fraction*buffer)

    Returns None when even 1x is unsafe (stop wider than the
    maintenance requirement), which is the honest answer rather than a
    number nobody should trade at.
    """
    rate = maintenance_margin_rate(mmr)
    denominator = rate + float(stop_fraction) * SAFETY_BUFFER
    if denominator <= 0:
        return None
    ceiling = 1.0 / denominator
    return ceiling if ceiling >= 1.0 else None


def check_entry(side, entry, stop, leverage, mmr=None):
    """Full liquidation-safety verdict for one candidate.

    `passed` is False whenever the stop is not comfortably inside the
    liquidation price. This is a HARD veto, not a confidence
    adjustment: a position that liquidates before its stop is not a
    trade with worse odds, it is a trade whose risk model is wrong.
    """
    reasons = []
    try:
        entry = float(entry)
        stop = float(stop)
        leverage = float(leverage)
    except (TypeError, ValueError):
        # A candidate with unparseable geometry is refused, not raised:
        # this runs inside the decision path and must never be the
        # thing that kills a refresh.
        return {
            "passed": False,
            "leverage": None,
            "mmr": maintenance_margin_rate(mmr),
            "mmr_verified": verify_margin_rate_note(mmr),
            "stop_fraction": None,
            "liquidation_price": None,
            "liquidation_distance_fraction": None,
            "safe_leverage_ceiling": None,
            "reasons": ["unparseable entry/stop/leverage"],
        }

    stop_fraction = abs(entry - stop) / entry if entry else None
    liq_distance = liquidation_distance_fraction(leverage, mmr)
    ceiling = safe_leverage_for_stop(stop_fraction, mmr) if stop_fraction else None
    liq = liquidation_price(side, entry, leverage, mmr)
    direction = 1.0 if str(side).upper() == "BUY" else -1.0

    if stop_fraction is None or liq_distance is None or liq is None:
        passed = False
        reasons.append("insufficient inputs")
        stop_distance = liq_distance = None
    else:
        stop_distance = abs(entry - stop)
        # Distance from entry to liquidation, in price.
        liq_gap = abs(entry - liq)
        required = stop_distance * SAFETY_BUFFER
        passed = liq_gap > required
        if not passed:
            reasons.append(
                f"stop {stop_fraction * 100:.2f}% needs "
                f"{SAFETY_BUFFER}x buffer inside liquidation, but "
                f"liquidation at {leverage:.0f}x is only "
                f"{liq_distance * 100:.3f}% away"
            )
        if liq_distance <= 0:
            reasons.append(
                f"{leverage:.0f}x does not cover maintenance margin — "
                "liquidated at entry"
            )

    return {
        "passed": bool(passed),
        "leverage": leverage,
        "mmr": maintenance_margin_rate(mmr),
        "mmr_verified": verify_margin_rate_note(mmr),
        "stop_fraction": stop_fraction,
        "liquidation_price": liq,
        "liquidation_distance_fraction": liq_distance,
        "safe_leverage_ceiling": ceiling,
        "reasons": reasons,
    }