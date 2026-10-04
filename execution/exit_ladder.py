"""Staged exit ladder — scale out at tiers, ratchet the stop as tiers fill.

WHAT THIS IS FOR
----------------
The demo autopilot places one market entry plus one bracket (a single
take-profit and a single stop). That is the naive exit, and it is what
retail automation does by default: you either take the whole position
at target or you eat the full stop. Every professional venue we can
think of scales out instead, because the two halves of a trade have
different odds and should not share one exit.

The shape implemented here is the standard one:

    tier 1   30% of the position at 1R  -> stop moves to BREAK-EVEN
    tier 2   30% of the position at 2R  -> stop moves to TP1 (TP1 locked)
    tier 3   40% of the position at 3R  -> stop moves to TP2

Why that helps, mechanically: a trade that reaches 1R and then reverses
now closes at zero instead of -1R. The tail of full-stop losses is
what kills a fee-constrained book — see docs/ROUND_LOSS_ANALYSIS.md,
where 97 of 135 BTC MACD trades ended at the full stop. Cutting that
tail is worth more than any entry-side improvement available here.

HONEST LIMITS — READ BEFORE ENABLING
------------------------------------
- This REDUCES the average winner (you sell 30% early) in exchange for
  cutting the loss tail. Whether that is net-positive is an
  EMPIRICAL question answered by the backtest, not by this module.
  Do not assume it is better; measure it.
- Lot granularity is a hard constraint. One BTC lot cannot be split
  three ways. `build_ladder` returns a single-tier plan when the
  position is too small, rather than emitting fractional lots the
  exchange would reject.
- The ratchet only ever moves the stop TOWARDS profit, never back
  out. A stop that loosens is not a trailing stop.
- Nothing here is exchange-internal. A bracket that fills between
  ticks is detected on the next reconcile, so tier transitions are
  observed, not instantaneous.

The math is deliberately pure and separate from order placement:
`build_ladder` and `next_stop` take numbers and return numbers, so the
logic is testable without a venue.
"""

from __future__ import annotations

# (fraction of the position, target in R). Fractions must sum to 1.
DEFAULT_TIERS = (
    (0.30, 1.0),
    (0.30, 2.0),
    (0.40, 3.0),
)


def _round_lots(quantity, lot_size):
    """Floor to a whole number of tradable lots.

    Fractional lots are rejected by the exchange, so a 30% slice of a
    single lot is zero lots, not 0.3 of one.

    Uses config.instruments.lots_for_quantity rather than open-coding
    the division, because the naive form is WRONG on exactly the
    boundaries that matter here: `0.011 // 0.001` is 10.999999999999998
    and floors to 10, which silently left one lot of an 11-lot
    position unmanaged. lots_for_quantity already snaps ratios that
    land on an integer boundary.
    """
    if not lot_size or lot_size <= 0:
        return float(quantity)
    ratio = float(quantity) / float(lot_size)
    # Same near-integer snap config.instruments.lots_for_quantity
    # applies, expressed against lot_size (this function is handed a
    # size, not a symbol).
    nearest = round(ratio)
    lots = int(nearest) if abs(ratio - nearest) < 1e-6 else int(ratio)
    if lots < 0:
        lots = 0
    return float(lots) * float(lot_size)


def build_ladder(
    side,
    entry,
    stop,
    quantity,
    lot_size=1.0,
    tiers=DEFAULT_TIERS,
    price_precision=2,
):
    """Split `quantity` into reduce-only take-profit legs.

    Returns a dict with `legs` (each with price, lots, r) and `reason`
    when it degrades to a single leg.

    Degradation is explicit rather than silent: a one-lot position
    cannot be scaled out three ways, and emitting fractional legs would
    produce orders the venue rejects at send time — which is exactly
    the kind of failure that looks like "the autopilot sometimes does
    nothing".
    """
    try:
        side = str(side).upper()
        entry = float(entry)
        stop = float(stop)
        quantity = float(quantity)
    except (TypeError, ValueError):
        return {"legs": [], "reason": "bad inputs"}

    if side not in ("BUY", "SELL") or entry <= 0 or stop <= 0:
        return {"legs": [], "reason": "bad inputs"}

    risk = abs(entry - stop)
    if risk <= 0 or quantity <= 0:
        return {"legs": [], "reason": "degenerate geometry"}

    direction = 1.0 if side == "BUY" else -1.0

    # How many whole lots can actually be distributed?
    tradable = _round_lots(quantity, lot_size)
    if tradable <= 0:
        return {"legs": [], "reason": "below one lot"}

    planned = []
    assigned = 0.0
    for fraction, r_multiple in tiers:
        lots = _round_lots(tradable * float(fraction), lot_size)
        if lots <= 0:
            continue
        price = round(entry + direction * risk * float(r_multiple),
                      price_precision)
        planned.append({"r": float(r_multiple), "price": price, "lots": lots})
        assigned += lots

    if not planned:
        return {"legs": [], "reason": "too small to split"}

    leftover = round(tradable - assigned, 10)
    reason = None
    if leftover > 0:
        # Rounding left some size unassigned (e.g. 3 lots split
        # 30/30/40 floors to 0/0/1). Give the remainder to the LAST
        # leg so the whole position is always covered — leaving size
        # behind would mean an unmanaged residual position.
        planned[-1]["lots"] = round(planned[-1]["lots"] + leftover, 10)

    if len(planned) == 1:
        reason = (
            "position too small to split across tiers; single target "
            "plus stop"
        )

    return {"legs": planned, "reason": reason}


def next_stop(current_stop, side, entry, filled_r_values, ladder_legs):
    """The stop price once the given tiers have filled.

    The ratchet is one tier BEHIND the fills, which is the whole point:
    taking 30% off at 1R should leave the stop at BREAK-EVEN, not at
    1R — a stop already at TP1 would have been taken out by the same
    move that filled it.

        0 tiers filled -> the original stop
        1 tier  filled -> break-even (entry)
        2 tiers filled -> tier-1 price (TP1 profit locked)
        3 tiers filled -> tier-2 price

    Monotonic by construction: the result is never looser than
    `current_stop`, so the stop cannot walk backwards.
    """
    try:
        current_stop = float(current_stop)
        entry = float(entry)
    except (TypeError, ValueError):
        return current_stop

    filled = sorted(float(r) for r in (filled_r_values or []))
    if not filled:
        return current_stop

    # How many tiers are done? Use the ladder's own R values so a
    # non-standard ladder still maps correctly.
    if ladder_legs:
        order = [leg["r"] for leg in ladder_legs]
        done = sum(1 for r in filled if r in order)
    else:
        done = len(filled)

    # Price to ratchet to: break-even after one fill, then the tier
    # BEFORE the highest filled one.
    if done <= 1:
        target = entry
    else:
        achieved = max(filled)
        earlier = [leg["price"] for leg in ladder_legs
                   if leg["r"] < achieved]
        target = max(earlier) if earlier else entry

    direction = 1.0 if str(side).upper() == "BUY" else -1.0
    candidate = target
    # Never loosen.
    if direction > 0:
        return max(current_stop, candidate)
    return min(current_stop, candidate)


def tiers_filled(entry_quantity, remaining_quantity, ladder_legs):
    """Which tiers have filled, inferred from how much size has LEFT.

    Walks the legs in order accumulating the size that has been
    released; a leg counts as filled once the release covers it (with
    half a lot of tolerance so whole-lot float arithmetic cannot leave
    a tier permanently 'unfilled' by a rounding crumb).
    """
    if not ladder_legs:
        return []
    try:
        released = float(entry_quantity) - float(remaining_quantity)
    except (TypeError, ValueError):
        return []
    if released <= 0:
        return []

    filled = []
    cumulative = 0.0
    for leg in ladder_legs:
        cumulative += float(leg["lots"])
        if released >= cumulative - (float(leg["lots"]) * 0.5):
            filled.append(leg["r"])
    return filled