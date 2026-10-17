"""Realised fee measurement — what the exchange ACTUALLY charged.

WHY THIS EXISTS (2026-10-03)
---------------------------
Every fee number in this system is derived from ``config.instruments``
— the LIST tier, 0.05% taker + 18% GST = 0.059%/side. The journal's
``fees`` field is computed FROM that constant (storage/size_math.py ->
``compute_correction``), so it is a model output wearing a
measurement's name. It cannot confirm or refute a fee tier, because
every value it could ever report was assumed on the way in.

The exchange already tells us. A ``/v2/fills`` row carries
``commission`` — the fee actually charged for that fill. This module
turns those rows into the one number the system has never had: the
realised per-side rate, per fill.

THE UNIT TRAP (this is the whole reason this is its own module)
-------------------------------------------------------------
Prices are quoted in USD; Delta India SETTLES in INR. ``commission``
therefore arrives denominated in INR while ``price * size * lot_size``
is USD. Dividing one by the other yields a number ~86x too large that
looks superficially plausible and would be read as an enormous fee
rate. execution/live_state.py:58 already refused this exact mistake
("mixing raw INR with USD by max() would be a unit error").

So the conversion is explicit and never inferred:

* the commission currency is read from the fill when the exchange
  states it, else assumed ``INR`` (Delta India's settlement currency)
  and LABELLED as assumed in the output;
* the INR-per-USD rate comes from ``AEGIS_INR_PER_USD`` ONLY — there
  is no default, because a guessed FX rate would silently manufacture
  a rate that looks measured;
* when the rate cannot be derived, this returns ``None`` plus a
  ``reason``. It never returns 0.0 to mean "unknown" — that is the
  distinction between "the exchange charged nothing" and "we do not
  know", and conflating them is the failure this whole P0 exists to
  prevent.

WHAT IT DOES NOT DO
-------------------
It does not touch PnL. ``fees`` on a journal record remains the
modelled number, because the model is what the learning corpus is
built on and silently swapping it would rewrite history. This is
purely additive: ``fees_realised`` is attached alongside so the two
can be compared. See execution/demo_recorder.py::_record_close.
"""

import json
import os

from config.instruments import fee_rate
from core.paths import DATA_DIR

# Delta India settles in INR; prices quote in USD. See module docstring.
ASSUMED_COMMISSION_CURRENCY = "INR"

# INR per 1 USD. Deliberately has no default: see module docstring.
#
# Re-exported from config.fx rather than re-declared. This file and
# config/fx.py used to carry their own copy of FX_ENV and their own
# inr_per_usd() below, byte for byte. That is a drift hazard with real
# consequences on a live path: if the display-side copy in config.fx is
# ever corrected, this one keeps reading the old behaviour and the
# journal disagrees with the panel about the same environment variable,
# and nothing fails loudly. One definition, imported.
from config.fx import FX_ENV, inr_per_usd  # noqa: F401  (re-exported)

# Fill-level measurement store. Every execution path that can see
# Delta's own commission writes here in the SAME shape, so a demo
# close, a live order fill and (one day) a testnet run are measured by
# one aggregator -- learning/realised_fee_tier.py -- instead of each
# path growing its own version of the number. Append-only and
# tear-safe: a writer killed mid-line loses one row, not the file.
MEASUREMENT_JOURNAL_PATH = DATA_DIR / "execution" / "realised_fees.jsonl"


def fills_for_product(rows, product_id):
    """Only the fills that belong to `product_id`.

    The venue IGNORES the product_id query parameter. Measured
    2026-10-16: `/v2/fills?product_id=<three different ids>` answered
    with the SAME ten rows -- same fill ids, prices belonging to
    BTC/SOL/DOGE -- so a reader that trusts the server filter bills one
    product's commission to another product's journal entry, and the
    measured fee tier is then a blend of whatever the account traded.

    Each fill carries its own `product_id`, so the filter is applied
    here. A row without one is DROPPED rather than attributed by
    position: an unattributable fill must not be billed to the product
    that happened to ask.
    """
    wanted = int(product_id)
    kept = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        try:
            if int(row.get("product_id") or 0) != wanted:
                continue
        except (TypeError, ValueError):
            continue
        kept.append(row)
    return kept


def _number(value):
    """Delta returns numerics as strings; None/''/junk -> None."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None





def commission_of(row):
    """The fee the exchange charged on one fill, plus its currency.

    Returns ``(amount, currency, currency_is_assumed)``. ``amount`` is
    None when the fill carries no commission field at all, which is
    different from a commission of zero.
    """
    amount = _number((row or {}).get("commission"))
    stated = (
        (row or {}).get("commission_currency")
        or (row or {}).get("settlement_currency")
        or (row or {}).get("currency")
    )
    stated = str(stated).upper() if stated else None
    if stated and stated in ("USDT", "USDC"):
        stated = "USD"
    return amount, stated or ASSUMED_COMMISSION_CURRENCY, not stated


def fill_notional_usd(row, lot_size):
    """USD notional traded by one fill: price x contracts x lot_size."""
    price = _number((row or {}).get("price"))
    size = _number((row or {}).get("size"))
    if price is None or size is None:
        return None
    try:
        lot = float(lot_size)
    except (TypeError, ValueError):
        return None
    if lot <= 0:
        return None
    return abs(price * size * lot)


def realised_rate_for_row(row, lot_size):
    """Realised fee rate for ONE fill, or None with a reason.

    The returned dict is always safe to serialise into the journal.
    """
    amount, currency, assumed = commission_of(row)
    notional = fill_notional_usd(row, lot_size)
    out = {
        "id": str((row or {}).get("id") or ""),
        "side": str((row or {}).get("side") or ""),
        "role": str((row or {}).get("role") or ""),
        "price": _number((row or {}).get("price")),
        "size": _number((row or {}).get("size")),
        "commission": amount,
        "commission_currency": currency,
        "commission_currency_assumed": assumed,
        "notional_usd": notional,
        "realised_rate": None,
        "reason": None,
    }
    if amount is None:
        out["reason"] = "no_commission_field"
        return out
    if not notional:
        out["reason"] = "no_notional"
        return out
    if currency == "USD":
        out["realised_rate"] = amount / notional
        return out
    if currency != ASSUMED_COMMISSION_CURRENCY:
        out["reason"] = f"unsupported_currency:{currency}"
        return out
    fx = inr_per_usd()
    if fx is None:
        out["reason"] = f"fx_missing:{FX_ENV}"
        return out
    out["fx_inr_per_usd"] = fx
    out["realised_rate"] = amount / (notional * fx)
    return out


def summarise(fill_rows, symbol, lot_size, leg):
    """Aggregate realised fee rate over the fills of one leg.

    ``leg`` is "entry" or "exit" and is carried into the output so a
    round trip can be read off directly. Returns a dict with the
    per-fill rows, the realised aggregate rate, and the modelled rate
    the config would have predicted for the same fills — the ratio of
    those two is the number that settles the fee-tier question.
    """
    rows = [realised_rate_for_row(r, lot_size) for r in (fill_rows or [])]
    out = {
        "leg": leg,
        "fills": rows,
        "fill_count": len(rows),
        "commission_total": None,
        "commission_currency": None,
        "notional_total_usd": None,
        "realised_rate": None,
        "realised_rate_bps": None,
        "modelled_rate": None,
        "realised_over_modelled": None,
        "reason": None,
    }
    amounts = [r["commission"] for r in rows if r["commission"] is not None]
    notionals = [
        r["notional_usd"] for r in rows if r["notional_usd"] is not None
    ]
    out["commission_total"] = sum(amounts) if amounts else None
    out["notional_total_usd"] = sum(notionals) if notionals else None
    if rows:
        currencies = {r["commission_currency"] for r in rows}
        out["commission_currency"] = (
            currencies.pop() if len(currencies) == 1 else None
        )
        assumed = any(r["commission_currency_assumed"] for r in rows)
        if assumed and out["commission_currency"]:
            out["commission_currency"] += "_ASSUMED"

    try:
        out["modelled_rate"] = fee_rate(symbol, "taker")
    except Exception:  # noqa: BLE001 - measurement must never break a close
        out["modelled_rate"] = None

    rates = [r["realised_rate"] for r in rows if r["realised_rate"] is not None]
    if not rates:
        reasons = sorted({r["reason"] for r in rows if r["reason"]})
        out["reason"] = ",".join(reasons) if reasons else "no_fills"
        return out

    # Weight by notional so a 1-lot fill and a 20-lot fill both count
    # in proportion to the money actually charged against them.
    weighted = 0.0
    total = 0.0
    for row in rows:
        if row["realised_rate"] is None or not row["notional_usd"]:
            continue
        weighted += row["realised_rate"] * row["notional_usd"]
        total += row["notional_usd"]
    out["realised_rate"] = (weighted / total) if total else sum(rates) / len(rates)
    out["realised_rate_bps"] = round(out["realised_rate"] * 10000.0, 4)
    if out["modelled_rate"]:
        out["realised_over_modelled"] = round(
            out["realised_rate"] / out["modelled_rate"], 6
        )
    return out


def line_for(entry):
    """One-line human-readable printout for a per-fill entry."""
    rate = entry.get("realised_rate")
    rate_text = (
        f"{rate * 100:.5f}%" if rate is not None
        else f"unavailable ({entry.get('reason')})"
    )
    role = entry.get("role") or "?"
    return (
        f"fill {entry.get('id') or '?'} {entry.get('side') or '?'}/{role} "
        f"px={entry.get('price')} size={entry.get('size')} "
        f"commission={entry.get('commission')} "
        f"{entry.get('commission_currency')} "
        f"realised_rate={rate_text}"
    )


def leg_line(leg_summary):
    """One-line human-readable printout for a whole leg."""
    rate = leg_summary.get("realised_rate")
    ratio = leg_summary.get("realised_over_modelled")
    rate_text = (
        f"{rate * 100:.5f}%" if rate is not None
        else f"unavailable ({leg_summary.get('reason')})"
    )
    modelled = leg_summary.get("modelled_rate")
    ratio_text = (
        f" x{ratio:.3f} of modelled "
        f"{modelled * 100:.5f}%" if ratio is not None and modelled else ""
    )
    return (
        f"{leg_summary.get('leg')} leg: {leg_summary.get('fill_count')} fill(s), "
        f"commission={leg_summary.get('commission_total')} "
        f"{leg_summary.get('commission_currency')}, "
        f"realised_rate={rate_text}{ratio_text}"
    )

# -------------------------------------------------
# The shared capture point (2026-10-03)
# -------------------------------------------------
#
# WHY A SECOND FILE WHEN THE TRADE RECORD ALREADY CARRIES IT
# -----------------------------------------------------------
# The demo recorder writes `fees_realised` into the trade record,
# which is right: it rides along with the trade it belongs to. But the
# LIVE path closes positions through execution/order_manager.py and has
# no trade record to ride along on, and waiting for a close to learn
# what a single order cost is how a fee tier stays unknown for days.
#
# So both paths append the same fill-level measurement here, and
# learning/realised_fee_tier.py aggregates this file and the trade
# records together. One aggregator, one number, no per-path
# reimplementation of the arithmetic -- which is how the three paths
# would otherwise drift apart.


def _now_iso():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def capture(fills, symbol, lot_size, leg, path=None, provenance=None):
    """Summarise fills and append one measurement row to the journal.

    Returns the appended dict, or None when nothing measurable came
    back. Never raises: fee capture must not be able to fail an order
    that already went through. A leg with no commission field is still
    appended, WITH its reason, because "we looked and the exchange did
    not say" is a fact the aggregator needs and must be able to
    distinguish from "we never looked".
    """
    try:
        summary = summarise(fills, symbol, lot_size, leg)
    except Exception:  # noqa: BLE001 - measurement cannot break a fill
        return None
    # PROVENANCE (2026-10-04)
    # ---------------------
    # A fill whose commission was COMPUTED from config.instruments is
    # not a measurement of anything: it is the model multiplied by
    # itself, so its ratio to the model is exactly 1.0 by construction
    # and it can never reveal a fee tier. Only a commission the
    # exchange reported (/v2/fills) can do that.
    #
    # So the writer now stamps where the number came from, and
    # learning/realised_fee_tier.py refuses to measure a tier from
    # anything that is not "exchange". Before this, paper fills landed
    # in this same journal and were aggregated as if they were
    # observations -- which is how a 22.89x "measured tier" appeared.
    record = {
        "time": _now_iso(),
        "symbol": symbol,
        "leg": leg,
        "provenance": provenance,
        "legs": {leg: summary},
    }
    append(record, path=path)
    return record


def append(record, path=None):
    """Append one measurement row; OSError is reported, never raised."""
    target = path or MEASUREMENT_JOURNAL_PATH
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    except (OSError, TypeError, ValueError) as error:
        print("[REALISED FEES] journal append failed:", error)
        return False
    return True


def load_measurements(path=None):
    """Journal rows; a torn last line loses one row, never the file."""
    target = path or MEASUREMENT_JOURNAL_PATH
    rows = []
    try:
        with open(target, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return rows
