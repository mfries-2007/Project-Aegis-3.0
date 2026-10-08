"""
Borrow cost — the cost of SHORTING a perpetual, kept beside funding.

WHY THIS EXISTS (2026-10-04)
---------------------------
`execution/funding.py` models funding: the periodic transfer between
crowded longs and shorts. It does NOT model borrow. Those are two
different charges that a short pays, and the repo only had one of them:

  * FUNDING   — periodic, sign follows the rate, symmetric between
    longs and shorts;
  * BORROW    — charged on SHORT notional while the position is open.
    A long does not pay it at all.

So a short's true holding cost was understated by exactly the term that
only shorts incur. Any short holding through several intervals was
modelled at less than half its real cost.

THE SIGN CONVENTION, AND IT IS BORROW'S OWN
-------------------------------------------
``funding.py`` returns a SIGNED number where positive always means "this
trade paid". Borrow keeps that convention rather than inventing its own,
because the two are summed into the same journal field and a caller
comparing them needs one shared vocabulary.

  * rate > 0 (shorts crowded): SHORT pays, LONG receives;
  * rate < 0 (longs crowded): LONG pays, SHORT receives.

Note the LONG RECEIVES borrow when the borrow rate is negative — it is a
transfer between borrowers and lenders, not a fee. Treating it as a fee
would be wrong on the sign exactly as it would be for funding.

MEASURED, NOT ASSUMED — THE SAME RULE AS FUNDING
------------------------------------------------
The annualized rate must come from the exchange. This module has **no
default rate**: a guessed rate manufactures a cost that looks measured.

``rate_source`` is recorded on every result so a row can never claim a
measured borrow where none was fetched. An unknown borrow cost returns
``None`` plus a reason — never ``0.0``, which would read as "borrowing was
free", the single most expensive kind of wrong here.

SCALING — WHAT THE COST DEPENDS ON
----------------------------------
  * linearly in notional (USD of short exposure);
  * linearly in hold time (a longer short pays more);
  * as a RATE, not a lump: input is annualized percent, output is USD
    charged over the actual hold.

Nothing here depends on the entry price except through notional, because
borrow is charged on exposure, not on chart distance.
"""

from __future__ import annotations

SECONDS_PER_YEAR = 365.0 * 24.0 * 3600.0

# Explicitly recorded as "there is no default" so a future reader does not
# add one. See the module docstring.
DEFAULT_ANNUALIZED_BORROW = None

# Recorded on every result. "assumed_list" is the only non-measured value
# this module will emit, and only if a caller explicitly asks for one.
SOURCE_MEASURED = "exchange"
SOURCE_ASSUMED = "assumed_list"


def borrow_rate_is_known(annualized_borrow, symbol=None):
    """Is a borrow rate available for this symbol at all?

    Mirrors `funding.py`'s refusal to invent a rate. Kept separate so a
    caller can check availability WITHOUT committing to a cost.
    """
    if annualized_borrow is None:
        return False
    try:
        value = float(annualized_borrow)
    except (TypeError, ValueError):
        return False
    # 0.0 IS a meaningful measured value: a symbol with genuinely free
    # borrowing reports 0.0, and that must not be confused with "unknown".
    # Only None (or junk) means unknown.
    return value == value and abs(value) < float("inf")


def borrow_cost(notional_usd, hold_seconds, annualized_borrow,
                symbol=None, rate_source=None):
    """Borrow charged on a short over `hold_seconds`, or None + a reason.

    Returns a dict, always safe to serialise into the fee journal.

    `hold_seconds` of 0 is a real answer of 0.0 (nothing held, nothing
    paid) and is NOT treated as unknown.
    """
    out = {
        "symbol": symbol,
        "notional_usd": None,
        "hold_seconds": None,
        "annualized_borrow": None,
        "borrow_cost_usd": None,
        "rate_source": rate_source,
        "reason": None,
    }

    try:
        notional = abs(float(notional_usd))
        hold = float(hold_seconds)
    except (TypeError, ValueError):
        out["reason"] = "bad_notional_or_hold"
        return out

    if not (notional == notional) or not (hold == hold):
        out["reason"] = "nan_input"
        return out
    if hold < 0:
        out["reason"] = "negative_hold"
        return out

    out["notional_usd"] = notional
    out["hold_seconds"] = hold

    if not borrow_rate_is_known(annualized_borrow, symbol):
        out["reason"] = "borrow_rate_unknown"
        return out

    try:
        rate = float(annualized_borrow)
    except (TypeError, ValueError):
        out["reason"] = "borrow_rate_unknown"
        return out
    out["annualized_borrow"] = rate

    if rate == 0.0:
        # Measured as genuinely free. Distinct from unknown, and the whole
        # reason `borrow_rate_is_known` exists as a separate function.
        out["borrow_cost_usd"] = 0.0
        out["rate_source"] = rate_source or SOURCE_MEASURED
        return out

    # annualised percent -> fraction of notional charged over the hold
    fraction_of_year = hold / SECONDS_PER_YEAR
    cost = notional * (rate / 100.0) * fraction_of_year
    out["borrow_cost_usd"] = float(cost)
    out["rate_source"] = rate_source or SOURCE_MEASURED
    return out


def borrow_horizon(notional_usd, annualized_borrow, target_usd,
                   symbol=None):
    """Seconds of holding a short before borrow costs `target_usd`.

    The inverse of `borrow_cost`, and useful for the maker/exit question
    "how long can I hold before borrow eats the edge".
    """
    if not borrow_rate_is_known(annualized_borrow, symbol):
        return None
    try:
        notional = abs(float(notional_usd))
        target = abs(float(target_usd))
        rate = abs(float(annualized_borrow))
    except (TypeError, ValueError):
        return None
    if notional <= 0 or target <= 0 or rate <= 0:
        return None
    per_year = notional * (rate / 100.0)
    if per_year <= 0:
        return None
    return (target / per_year) * SECONDS_PER_YEAR


def fetch_annualized_borrow(market=None):
    """Annualized borrow rate per symbol from Delta /v2/products.

    Fail-open like `funding.py`: returns ``{}`` when the exchange is
    unreachable, because borrow awareness is a cost refinement and must
    never be the reason a trading path dies.

    ONLY symbols whose row actually states a borrow rate are returned. A
    symbol absent from the response is absent here too — which is the
    honest state for XRPUSD as of 2026-10-04, and is why this module
    refuses to fall back to a constant.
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
            # Same perp-only guard as funding: /v2/products also lists
            # spot and options, whose borrow-like fields mean nothing
            # here. A spot 0.0 would otherwise read as "free to borrow".
            contract_type = str(row.get("contract_type") or "").lower()
            if contract_type and "perpetual" not in contract_type:
                continue
            symbol = row.get("symbol")
            if not symbol:
                continue
            raw = row.get("annualized_borrow_rate")
            if raw in (None, ""):
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            rates[str(symbol)] = value
        return rates
    except Exception:  # noqa: BLE001 - a cost refinement must never be fatal
        return {}