"""XRP MICRO -- admission arithmetic for a 1m/5m book (2026-11-04).

Built for one symbol (XRPUSD) and one mode (MICRO). Everything in this
module is deliberately about *money*, not about signals: the strategy
decides direction, this decides whether the trade can pay for itself and
how big it may be.

The three numbers that make a micro book different from the swing book:

1. Cost is a fixed 0.0525% of notional per round trip (0.04% fee plus
   about one tick of spread). At a 0.40% target that is a 13% tax on
   every win. At a 0.10% target it is 53% -- which is why the cost floor
   below is a hard refusal and not a preference.

2. One lot is 1 XRP (~$1.62) and lots are whole integers, so on a $1
   account the smallest possible position already risks ~1.95% at a
   1.20% stop. A risk target below that does not size small, it sizes
   zero lots.

3. Leverage multiplies the cost as well as the edge. At 20x the round
   trip costs 1.05% of the balance; at 60x it costs 3.2%. A "win" that
   is smaller than the cost is a loss, so the geometry has to clear the
   cost by a wide multiple before leverage means anything.
"""

from __future__ import annotations

LOT_SIZE = 1.0
TICK_SIZE = 0.0001
MAKER_FEE_RATE = 0.0002
MAKER_ROUND_TRIP = 2.0 * MAKER_FEE_RATE
# One tick each way on XRP is ~0.00625% of price; assume one tick total so
# the estimate stays generous rather than pessimistic.
SPREAD_COST = 0.000125
COST_PER_ROUND_TRIP = MAKER_ROUND_TRIP + SPREAD_COST

# A target must be at least this many times the round-trip cost. 4x means
# costs eat at most 25% of a win; below that no winrate saves the book.
MIN_TARGET_COST_MULTIPLE = 4.0

# Margin the venue lets us post, as a notional multiple of the balance.
MAX_LEVERAGE = 100.0


def round_to_tick(price: float) -> float:
    """Snap a price to the exchange tick."""

    return round(round(price / TICK_SIZE) * TICK_SIZE, 6)


def cost_pct() -> float:
    return COST_PER_ROUND_TRIP


def min_target_pct() -> float:
    """Smallest target the cost structure can support."""

    return COST_PER_ROUND_TRIP * MIN_TARGET_COST_MULTIPLE


def geometry_from_atr(atr_pct: float, tp_atr: float, sl_atr: float):
    """(target, stop) as fractions of price, scaled by volatility.

    Volatility scaling is the point of a micro book: a 0.40% target is
    a two-hour move in a quiet tape and a two-minute move in a fast one.
    The cost floor still applies afterwards, because a fast tape makes
    the *cost* relatively smaller but never free.
    """

    if atr_pct is None or atr_pct <= 0:
        return None

    tp = atr_pct * tp_atr
    sl = atr_pct * sl_atr
    floor = min_target_pct()
    if tp < floor:
        return None
    return tp, sl


def lots_for_risk(balance, price, sl_pct, risk_pct):
    """Whole lots that put `risk_pct` of the balance at the stop.

    Returns 0 when the risk budget cannot fund even one lot -- a distinct
    outcome from "wiped", and the one that actually happens on a small
    balance with a tight risk target.
    """

    if not balance or balance <= 0 or not price or price <= 0:
        return 0
    if sl_pct is None or sl_pct <= 0 or risk_pct is None or risk_pct <= 0:
        return 0
    risk_per_lot = price * sl_pct * LOT_SIZE
    if risk_per_lot <= 0:
        return 0
    budget = balance * risk_pct
    return int(budget // risk_per_lot)


def max_affordable_lots(balance, price, leverage=MAX_LEVERAGE):
    """Lots the margin allows, ignoring risk (the venue's hard ceiling)."""

    if not balance or balance <= 0 or not price or price <= 0:
        return 0
    notional_cap = balance * leverage
    return int(notional_cap // (price * LOT_SIZE))


def margin_used(balance, lots, price):
    """Fraction of the balance posted as margin at max leverage."""

    if not balance or balance <= 0:
        return 0.0
    return (lots * price * LOT_SIZE) / (balance * MAX_LEVERAGE)


def admit(
    entry,
    take_profit,
    stop_loss,
    *,
    balance=1.0,
    risk_pct=0.02,
    leverage=MAX_LEVERAGE,
    lots=None,
):
    """Gate a candidate on cost, geometry and size.

    Returns ``(allowed, reasons, lots)``. The reasons are written to be
    readable in a journal, because "why did it not trade" is the question
    an operator asks at exactly the wrong moment.
    """

    reasons = []

    if entry is None or entry <= 0:
        return False, ["no entry price"], 0
    if take_profit is None or stop_loss is None:
        return False, ["no geometry"], 0

    tp_pct = abs(take_profit - entry) / entry
    sl_pct = abs(stop_loss - entry) / entry

    if sl_pct <= 0:
        return False, ["zero stop distance"], 0

    reward_ratio = tp_pct / sl_pct
    breakeven_wr = 1.0 / (1.0 + reward_ratio)
    # Fees and spread shift the bar: the win must also pay the cost.
    breakeven_wr_fees = (sl_pct + COST_PER_ROUND_TRIP) / (sl_pct + tp_pct)

    if tp_pct < min_target_pct():
        reasons.append(
            f"target {100 * tp_pct:.3f}% under cost floor "
            f"{100 * min_target_pct():.3f}%"
        )

    if lots is None:
        lots = lots_for_risk(balance, entry, sl_pct, risk_pct)

    if lots <= 0:
        reasons.append(
            f"risk {100 * risk_pct:.2f}% cannot fund one lot "
            f"(one lot risks {100 * entry * sl_pct * LOT_SIZE / balance:.2f}%)"
        )
    elif lots > max_affordable_lots(balance, entry, leverage):
        reasons.append(
            f"{lots} lots exceed margin at {leverage:.0f}x"
        )

    return (not reasons), reasons, lots
