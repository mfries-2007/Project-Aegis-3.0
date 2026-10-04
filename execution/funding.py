"""Perpetual funding cost — the one trading cost this system did not model.

WHY THIS EXISTS (2026-10-04, A3)
--------------------------------
Two costs were tracked and one was not. Fees were modelled from
``config.instruments`` and then, once that proved circular, MEASURED from
``/v2/fills`` (see ``execution/realised_fees.py``). Funding was not
modelled, not measured, and not mentioned anywhere except two comments
waving at it (``learning/periodicity.py``, ``learning/hold_time_quantiles.py``).

That omission is material at the measured hold times. docs/REMAINING_WORK
records a 3-6h average hold; Delta India exchanges funding every 8h, so
a swing routinely crosses one boundary and pays it.

THE SIGN, AND WHY IT IS THE OPPOSITE OF WHAT PEOPLE ASSUME
-----------------------------------------------------------
Funding is NOT a fee you always pay. It is a transfer between longs and
shorts, and WHICH side pays depends on the sign of the rate:

  * rate > 0 (longs crowded): LONG pays, SHORT receives;
  * rate < 0 (shorts crowded): SHORT pays, LONG receives.

So "funding costs X" is meaningless without a side. A backtest that
subtracted a flat funding toll from every trade would be wrong twice
over — wrong on the sign and wrong on the size. This module returns a
SIGNED number: positive always means "this trade paid", negative always
means "this trade received", for both sides.

MEASURED, NOT ASSUMED
---------------------
``annualized_funding`` is read live from Delta's ``/v2/products``
(measured 2026-10-04: BTCUSD 10.95, ETHUSD 10.95, SOLUSD 32.85,
DOGEUSD 10.95). It is a percentage-per-year figure, NOT a per-interval
rate, so it must be divided by the number of intervals per year.

Two things this module refuses to do:

1. **Assume the funding interval.** Delta's own contract page says the
   schedule is "broadly every 8 hours" but that "exact intervals may
   vary depending on the product, such as 1 hour, 2 hours, or 4 hours".
   Getting this wrong scales every number here linearly. So
   ``interval_hours`` is a REQUIRED argument wherever a cost is produced,
   never a defaulted constant baked into the arithmetic.

2. **Invent a rate for an unmeasured symbol.** With no ``annualized_funding``
   the functions return ``None`` plus a ``reason``. As in
   ``execution/realised_fees.py``, ``None`` means "unknown" and is never
   silently rendered as ``0.0`` — a zero funding cost is a real claim
   about money and must never stand in for ignorance.

WHAT THIS DOES NOT DO
---------------------
It does not change PnL. ``pnl`` on a journal record stays as-is; funding
is reported ALONGSIDE it, the same additive contract as
``fees_realised``. Retroactively rewriting historical PnL would make
every already-written number a lie, and the corpus those numbers built
would no longer be reproducible from its inputs.
"""

from __future__ import annotations

import math

# CURRENCY: Delta's settlement currency for funding is the same as for
# commission -- prices quote USD, money moves INR. So a funding AMOUNT read
# from a wallet transaction is INR and must be converted before it can be
# compared with the USD notional used here; mixing the two is the ~86x
# error execution/realised_fees.py exists to prevent. The functions below
# take USD notional directly and never touch a raw amount, so this note is
# a warning for whoever wires a wallet read in later.
#
# SETTLEMENT GRID: at the documented 8h interval Delta settles at
# 00:00/08:00/16:00 UTC (05:30/13:30/21:30 IST). The grid is DERIVED from
# the interval below rather than hardcoded, because at a 1h interval the
# settlements are every hour, not those three marks.
#
# The intervals Delta actually documents for perpetuals. Its contract page
# says the schedule is "broadly every 8 hours" but that "exact intervals
# may vary depending on the product, such as 1 hour, 2 hours, or 4 hours".
# Only these four are attested. Dividing 24 evenly is NECESSARY but not
# SUFFICIENT: 3h divides 24 cleanly, yet Delta does not settle every 3h,
# so accepting it would produce plausible numbers for a schedule that
# does not exist. At an interval SHORTER than 8h the settlements are not
# the three 8h marks above -- a 1h interval settles on every hour -- so
# the grid is derived from the interval rather than hardcoded.
SUPPORTED_INTERVAL_HOURS = (1, 2, 4, 8)

DAYS_PER_YEAR = 365.0


def intervals_per_year(interval_hours: float) -> float:
    """How many funding payments a year at this interval.

    Raises on a non-positive interval rather than returning infinity: an
    infinite interval count would make every downstream cost NaN, and a
    NaN that looks like a number is worse than a loud failure.
    """
    if interval_hours is None or interval_hours <= 0:
        raise ValueError(
            f"interval_hours must be > 0, got {interval_hours!r}. Delta "
            "varies the funding interval per product, so it is measured, "
            "not defaulted."
        )
    hours_per_year = DAYS_PER_YEAR * 24.0
    return hours_per_year / float(interval_hours)


def per_interval_rate(
    annualized_pct: float | None,
    interval_hours: float,
) -> float | None:
    """Annualised percent -> signed fractional rate for ONE interval.

    ``annualized_pct`` is Delta's own percentage-per-year figure (10.95
    means 10.95%/yr, NOT 0.1095). Returns a FRACTION, so 10.95% at an
    8h interval is 0.1095 / 1095 = 1.0e-4.

    Returns ``None`` when the rate is unknown. The caller gets ``None``,
    never 0.0, because "we did not measure it" and "funding was free" are
    different claims.
    """
    if annualized_pct is None:
        return None
    try:
        rate = float(annualized_pct)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(rate):
        return None
    return (rate / 100.0) / intervals_per_year(interval_hours)


def boundaries_crossed(
    opened_at: float,
    closed_at: float,
    interval_hours: float,
) -> int:
    """How many funding settlements a hold spans.

    Counts settlement instants in the half-open interval
    ``(opened_at, closed_at]``: a trade opened exactly at a settlement
    has NOT crossed the next one, and a trade closed exactly at a
    settlement HAS paid it. Both edges matter and getting them backwards
    double-counts at the boundary.

    ``interval_hours`` must divide 24 evenly (Delta uses 1/2/4/8h); a
    value that does not is rejected rather than approximated, because
    "approximately every 3h" is not a funding schedule.
    """
    if interval_hours <= 0:
        raise ValueError(f"interval_hours must be > 0, got {interval_hours!r}")
    if interval_hours not in SUPPORTED_INTERVAL_HOURS:
        raise ValueError(
            f"interval_hours={interval_hours} is not a Delta funding "
            f"interval; documented intervals are {SUPPORTED_INTERVAL_HOURS}"
        )
    if closed_at <= opened_at:
        return 0

    # Derive the settlement grid from the interval. At 8h this yields the
    # documented 00/08/16 UTC marks; at 1h it yields all 24 hours.
    step = int(interval_hours)
    settlement_hours = tuple(range(0, 24, step))

    start_day = math.floor(opened_at / 86400.0)
    end_day = math.floor(closed_at / 86400.0)
    count = 0
    # Walk whole UTC days rather than iterating every second: a hold of
    # days would otherwise be O(hours) for no reason.
    for day in range(int(start_day), int(end_day) + 1):
        day_start = day * 86400.0
        for hour in settlement_hours:
            settlement = day_start + hour * 3600.0
            if opened_at < settlement <= closed_at:
                count += 1
    return count


def funding_cost(
    side: str,
    annualized_pct: float | None,
    interval_hours: float,
    opened_at: float,
    closed_at: float,
    notional_usd: float | None = None,
) -> dict:
    """Signed funding for one hold.

    SIGNED: positive means the trade PAID, negative means it RECEIVED.
    This holds for longs and shorts alike, which is the entire reason
    the return is a dict and not a bare float — the caller must be able
    to tell "paid 0.4 USD" from "we could not measure this".

    ``side`` is ``BUY``/``LONG`` or ``SELL``/``SHORT``.

    The sign rule:
      * rate > 0: longs pay  -> LONG cost positive, SHORT cost negative
      * rate < 0: shorts pay -> SHORT cost positive, LONG cost negative
    """
    side_key = str(side or "").upper()
    if side_key in ("BUY", "LONG"):
        is_long = True
    elif side_key in ("SELL", "SHORT"):
        is_long = False
    else:
        return {
            "paid": None,
            "reason": f"unrecognised side {side!r}",
            "crossings": 0,
        }

    if interval_hours is None or interval_hours <= 0:
        return {
            "paid": None,
            "reason": "no measured funding interval for this product",
            "crossings": 0,
        }

    crossings = boundaries_crossed(opened_at, closed_at, interval_hours)
    interval_rate = per_interval_rate(annualized_pct, interval_hours)
    if interval_rate is None:
        return {
            "paid": None,
            "reason": (
                "annualized_funding not measured for this symbol; "
                "Delta /v2/products carries no rate"
            ),
            "crossings": crossings,
            "interval_rate": None,
        }

    # Positive rate => longs pay. A long holding across `crossings`
    # settlements pays crossings * rate * notional; a short receives it.
    magnitude = abs(interval_rate) * crossings
    receives = (interval_rate > 0) != is_long  # XOR: sign flips by side
    sign = -1.0 if receives else 1.0

    if crossings == 0:
        return {
            "paid": 0.0,
            "reason": None,
            "crossings": 0,
            "interval_rate": interval_rate,
            "receives": False,
        }

    if notional_usd is None:
        return {
            "paid": None,
            "reason": (
                "notional_usd required to express funding as money; "
                "funding is charged on position notional"
            ),
            "crossings": crossings,
            "interval_rate": interval_rate,
            "receives": receives,
        }

    return {
        "paid": sign * magnitude * float(notional_usd),
        "reason": None,
        "crossings": crossings,
        "interval_rate": interval_rate,
        "receives": receives,
    }


def funding_horizon(
    side: str,
    annualized_pct: float | None,
    interval_hours: float,
    notional_usd: float,
    hours: float,
) -> dict:
    """Funding a hold of ``hours`` would pay if it crossed every boundary.

    Unlike ``funding_cost`` this does not need entry/exit timestamps, so
    it is the form usable at DECISION time, where the exit is unknown.
    The expected number of crossings over a horizon is ``hours /
    interval_hours``, which is a linear expectation rather than a count;
    it is deliberately not rounded, because rounding a cost UP is how a
    filter ends up rejecting trades that would have been fine.
    """
    if interval_hours is None or interval_hours <= 0:
        return {"paid": None, "reason": "no measured funding interval"}
    interval_rate = per_interval_rate(annualized_pct, interval_hours)
    if interval_rate is None:
        return {"paid": None, "reason": "annualized_funding not measured"}
    if notional_usd is None:
        return {"paid": None, "reason": "notional_usd required"}

    side_key = str(side or "").upper()
    if side_key in ("BUY", "LONG"):
        is_long = True
    elif side_key in ("SELL", "SHORT"):
        is_long = False
    else:
        return {"paid": None, "reason": f"unrecognised side {side!r}"}

    expected_crossings = max(0.0, float(hours)) / float(interval_hours)
    magnitude = abs(interval_rate) * expected_crossings
    receives = (interval_rate > 0) != is_long
    sign = -1.0 if receives else 1.0
    return {
        "paid": sign * magnitude * float(notional_usd),
        "reason": None,
        "expected_crossings": expected_crossings,
        "interval_rate": interval_rate,
        "receives": receives,
    }


def breakeven_move(
    annualized_pct: float | None,
    interval_hours: float,
    hours: float,
) -> dict | None:
    """Fractional price move that exactly cancels expected funding.

    This is the comparison that makes funding actionable: a filter can
    only sensibly reject a trade when the funding toll exceeds the move
    the trade is aiming for. Returns ``None`` when unmeasured.
    """
    interval_rate = per_interval_rate(annualized_pct, interval_hours)
    if interval_rate is None:
        return None
    expected = max(0.0, float(hours)) / float(interval_hours)
    return abs(interval_rate) * expected


def line_for(summary: dict) -> str:
    """One human-readable line. Never invents a number it does not have."""
    if not summary:
        return "[FUNDING] no data"
    paid = summary.get("paid")
    if paid is None:
        return f"[FUNDING] unknown ({summary.get('reason') or 'no reason given'})"
    crossings = summary.get("crossings")
    detail = "" if crossings is None else f" over {crossings} crossing(s)"
    direction = "RECEIVED" if paid < 0 else "paid"
    return f"[FUNDING] {abs(paid):.4f} USD {direction}{detail}"


def fetch_annualized_funding(market=None) -> dict:
    """Live ``annualized_funding`` per symbol from Delta /v2/products.

    Fail-open: returns ``{}`` when the exchange is unreachable rather
    than raising, because funding awareness is a cost *refinement* and
    must never be the reason a trading path dies.
    """
    try:
        if market is None:
            from exchange.market import MarketService

            market = MarketService()
        payload = market.products()
        rows = payload.get("result") if isinstance(payload, dict) else payload
        rates: dict[str, float] = {}
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            # ONLY perpetuals. /v2/products also lists spot pairs and
            # option series, and those carry annualized_funding values
            # that are not funding rates at all: spot BTC_INR reports
            # 0.0, which would sail through the arithmetic as a
            # MEASURED zero and quietly become "this trade paid no
            # funding". Spot does not have funding. Options settle it
            # into the premium instead. Filtering here is what keeps
            # the None-vs-0.0 distinction honest.
            if row.get("contract_type") != "perpetual_futures":
                continue
            symbol = row.get("symbol")
            value = row.get("annualized_funding")
            if not symbol or value is None:
                continue
            try:
                rate = float(value)
            except (TypeError, ValueError):
                continue
            # A perpetual quoting a literal 0.0 is reporting nothing
            # useful; record it as unmeasured rather than as free.
            if rate == 0.0:
                continue
            rates[symbol] = rate
        return rates
    except Exception:  # noqa: BLE001 - enrichment must not break trading
        return {}
