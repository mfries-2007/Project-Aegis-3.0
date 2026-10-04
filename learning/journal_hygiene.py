"""
Journal hygiene: which recorded trades are real, and which are litter.

THE PROBLEM THIS SOLVES
-----------------------
`data/trades/completed_trades.jsonl` holds 33 rows. 31 carry
`strategy: null` and 2 are labelled `SMOKE_TEST`. Their notionals run
from $25 to $41,636 — the top rows are larger than the $107 demo
account could ever fund. They are fixtures and smoke-test output
sharing a store with real trades.

Nothing downstream can be trusted while that is true:

- `learning/realised_fee_tier.py` measures realised fees FROM that
  journal and currently reports the account paying **22.89x** the
  modelled rate. That is not a fee finding; it is 148 fills totalling
  $434 of notional, i.e. $2.93 per fill — smoke-test sizing.
- `tools/trade_excel_export.py` reports cells at +$3,283 net on a $107
  account.
- `learning/features.py` trains the ML model on labels derived from the
  same rows, so the model learns from fixtures.

WHY A SIZE TEST, NOT A LABEL LIST
---------------------------------
A hardcoded list of known-bad rows goes stale the moment the next test
writes a fixture, and the failure is silent. Two independent,
structural tests catch rows regardless of who wrote them:

1. **Explicit markers.** `strategy` containing TEST/SMOKE/FIXTURE/
   DEMO_SYNTHETIC, or a `synthetic`/`is_test`/`test` flag. Cheap and
   precise when present.
2. **Implausible notional.** A trade larger than the account could
   fund. `position_size.py` caps notional at `balance x leverage`, so
   a row exceeding that cannot be a real trade on that account — no
   matter which label it carries.

The size test is the load-bearing one, because the worst rows carry no
label at all: 31 of 33 have `strategy: null`.
"""

from __future__ import annotations

import re

# Markers that mean "this row is not a real trade". Matched against
# the strategy name and any of the label fields below, case-insensitively.
FIXTURE_MARKERS = (
    "test",
    "smoke",
    "fixture",
    "dummy",
    "synthetic",
    "mock",
    "placeholder",
)

# Fields that may carry an explicit marker.
_LABEL_FIELDS = ("strategy", "strategy_name", "source", "mode", "origin")

# Fields that may carry a boolean test flag.
_FLAG_FIELDS = ("synthetic", "is_test", "test", "fixture")

# Default ceiling. Overridden by the caller whenever the real account
# size is known; the point is that a bound exists at all.
DEFAULT_MAX_NOTIONAL = 500.0

# ...and a plausibility FLOOR. The unit-test fills that produced the
# bogus "24x the modelled rate" were not too LARGE, they were too
# SMALL: a $0.10 fill on a $107 account. A notional that cannot fund a
# single lot is scaffolding, and no ceiling catches it.
#
# $1.00 is deliberately low. It is below anything the account could
# trade and far above the sub-dollar fixtures, so it filters litter
# without touching real trades at any plausible size.
DEFAULT_MIN_NOTIONAL = 1.0


def _num(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _text(value):
    return str(value or "").strip()


def notional_of(row):
    """USD notional implied by a row, or None when it does not say.

    Tries the explicit field first, then falls back to quantity x price.
    Missing beats zero: a row that never recorded size must not read as
    a $0 trade, which would look like "measured, and it was nothing".
    """
    row = row or {}
    for key in ("notional_usd", "notional", "notional_total_usd"):
        value = _num(row.get(key))
        if value:
            return abs(value)
    # Fee-journal rows nest the measurement one level down, under the
    # per-leg summary: {"leg": "entry", "legs": {"entry":
    # {"notional_total_usd": 0.1, ...}}}. Reading only the top level
    # would return None for every fee row, which is how 152 unit-test
    # legs survived the filter.
    legs = row.get("legs")
    if isinstance(legs, dict):
        for leg in legs.values():
            if not isinstance(leg, dict):
                continue
            value = _num(leg.get("notional_total_usd"))
            if value:
                return abs(value)
    quantity = _num(row.get("quantity"))
    price = None
    for key in ("entry_price", "entry", "price", "avg_entry_price"):
        price = _num(row.get(key))
        if price:
            break
    if quantity is not None and price:
        return abs(quantity * price)
    return None


def is_fixture_row(row, max_notional=DEFAULT_MAX_NOTIONAL,
                  min_notional=DEFAULT_MIN_NOTIONAL):
    """True when this row is a fixture, with the reason it was excluded.

    Returns (bool, reason). The reason is what makes a filtered-out
    row auditable — "excluded 31 rows" is not something anyone can
    check; "excluded 31 rows: 29 implausible notional, 2 marked SMOKE"
    is.
    """
    row = row or {}

    # 1. An explicit boolean flag wins, and is the most trustworthy.
    for key in _FLAG_FIELDS:
        value = row.get(key)
        if isinstance(value, bool) and value:
            return True, f"flagged {key}=True"
        if isinstance(value, str) and value.strip().lower() in (
            "true", "yes", "1"
        ):
            return True, f"flagged {key}={value!r}"

    # 2. A fixture word in a label field.
    for key in _LABEL_FIELDS:
        text = _text(row.get(key))
        if not text:
            continue
        lowered = text.lower()
        for marker in FIXTURE_MARKERS:
            if marker in lowered:
                return True, f"{key}={text!r} contains {marker!r}"

    # 3. Structurally impossible for this account. This is the one that
    #    catches the unlabelled majority.
    notional = notional_of(row)
    if notional is not None:
        if max_notional and notional > max_notional:
            return (
                True,
                f"notional ${notional:,.2f} exceeds ${max_notional:,.2f}",
            )
        if min_notional and 0 < notional < min_notional:
            return (
                True,
                f"notional ${notional:,.2f} under ${min_notional:,.2f}",
            )
    return False, ""


def is_fixture_leg(leg, max_notional=DEFAULT_MAX_NOTIONAL,
                   min_notional=DEFAULT_MIN_NOTIONAL):
    """Is this individual leg measurement a fixture?

    Needed because a fee-journal ROW holds one leg per side of the round
    trip, and each leg carries its OWN notional. Judging the row by
    whichever leg happens to come first let $0.10 test legs through
    whenever the row also carried a larger one -- the row survived while
    the measurement inside it was still scaffolding.

    Deciding per leg is also the honest unit: the fee tier is computed
    per leg, so that is the granularity at which "was this tradeable"
    has to be judged.
    """
    if not isinstance(leg, dict):
        return False, ""
    notional = _num(leg.get("notional_total_usd"))
    if notional is None:
        notional = _num(leg.get("notional_usd"))
    if notional is not None:
        if max_notional and notional > max_notional:
            return True, f"leg notional ${notional:,.2f} exceeds ${max_notional:,.2f}"
        if min_notional and 0 < notional < min_notional:
            return True, f"leg notional ${notional:,.2f} under ${min_notional:,.2f}"
    return False, ""


def keep_legs_of(row, max_notional=DEFAULT_MAX_NOTIONAL,
                 min_notional=DEFAULT_MIN_NOTIONAL):
    """The legs of a fee-journal row that are real measurements.

    Returns (kept_legs_dict, dropped_count).
    """
    legs = row.get("legs") if isinstance(row, dict) else None
    if not isinstance(legs, dict):
        return None, 0
    kept = {}
    dropped = 0
    for name, leg in legs.items():
        bad, _reason = is_fixture_leg(leg, max_notional, min_notional)
        if bad:
            dropped += 1
        else:
            kept[name] = leg
    return kept, dropped


def partition_rows(rows, max_notional=DEFAULT_MAX_NOTIONAL,
                  min_notional=DEFAULT_MIN_NOTIONAL):
    """Split rows into (real, fixture) with a reason breakdown.

    Rows that cannot be judged are kept as real: excluding a row
    because it was unreadable would silently discard evidence, which is
    the same class of bug as trusting a fixture.
    """
    real = []
    fixtures = []
    reasons = {}
    for row in rows or []:
        bad, reason = is_fixture_row(row, max_notional, min_notional)
        if bad:
            fixtures.append(row)
            key = reason.split("=")[0].split("$")[0].strip() or "marked"
            reasons[key] = reasons.get(key, 0) + 1
        else:
            real.append(row)
    return real, fixtures, reasons


def describe(rows, max_notional=DEFAULT_MAX_NOTIONAL,
            min_notional=DEFAULT_MIN_NOTIONAL):
    """A one-line-per-reason audit of what was excluded and what was not."""
    real, fixtures, reasons = partition_rows(
        rows, max_notional, min_notional
    )
    return {
        "total": len(rows or []),
        "real": len(real),
        "fixtures": len(fixtures),
        "reasons": reasons,
        "max_notional": max_notional,
        "min_notional": min_notional,
    }