"""
One running effective fee tier, measured from the journal.

WHAT THIS IS FOR
----------------
`config.instruments.fee_discount()` is a hand-entered guess. This module
turns the per-fill `fees_realised` measurements that
`execution/realised_fees.py` writes into every close into ONE number:
the discount the exchange actually applies. It is what the fee tier
should be set from, and what the terminal shows as drift between what
the model charged and what the exchange charged.

LIKE-FOR-LIKE, OR IT IS NOT A TIER
---------------------------------
The obvious aggregate -- mean(realised_over_modelled) over every leg --
is wrong, and wrong in a way that hides itself. A leg's ratio compares
that leg's realised rate against the model's TAKER rate, but a leg
filled as maker was never a taker trade. Averaging maker legs in
produces a number that is part tier discount and part maker rebate,
and it moves every time the maker lever is used more or less, with no
change to the account's tier at all.

So the tier is measured on TAKER legs only, like-for-like against the
modelled taker rate. Maker legs are reported separately (they are the
maker tier) and their share of notional is reported as the measured
maker/taker mix. Mixing the two is available as ``ratio_all`` and is
labelled as such.

WEIGHTED BY NOTIONAL, NOT BY FILL COUNT
--------------------------------------
A 1-lot fill and a 20-lot fill are one row each. Counting them equally
lets a dust fill outweigh the position it was attached to. Every rate
here is notional-weighted, using the same notional the fee was charged
against.

WHAT IS NOT HERE
----------------
Nothing in this module is allowed to invent a rate. A leg with no
commission field, no notional, or no FX produces a ``reason`` and is
counted in ``reasons`` rather than silently treated as zero — the
distinction execution/realised_fees.py refuses to collapse is
preserved all the way to the aggregate.

Fail-open everywhere: an unreadable journal yields an empty result with
``measured: False``, never an exception. Fee measurement must never be
able to break a trading decision or a panel refresh.
"""

from __future__ import annotations

import json

from config.instruments import LEG_EXIT, scalper_offer_active
from core.paths import DATA_DIR

COMPLETED_TRADES_PATH = DATA_DIR / "trades" / "completed_trades.jsonl"

# Fill-level rows appended by every execution path that gets fills from
# the exchange (live orders via execution/order_manager.py, demo closes
# via execution/demo_recorder.py). Same store, same shape, so a demo
# trade and a live trade are measured identically.
REALISED_FEES_PATH = DATA_DIR / "execution" / "realised_fees.jsonl"

# A discount learned from four fills is noise wearing a percentage.
# Both floors are deliberate: legs AND fills, so one fat leg split
# across many fills cannot promote itself into the configured tier.
MIN_LEGS_FOR_TIER = 10
MIN_FILLS_FOR_TIER = 30

# Same bar for the maker mix: the fill probability it feeds widens stops,
# so it earns its place on the same evidence standard as the tier.
MIN_FILLS_FOR_MAKER_SHARE = 30


def _number(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _read_jsonl(path):
    """Rows from an append-only file; a torn last line loses one row."""
    rows = []
    try:
        with open(path, encoding="utf-8") as handle:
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


def collect_records(trades_path=None, fills_path=None):
    """Every journal row that carries a realised-fee measurement.

    Trade records (demo/paper closes) carry `fees_realised` with both
    legs; fill records (live order fills) carry one summarised leg each.
    Both normalise to the same row shape here so the aggregation never
    has to know which path produced a measurement.

    The paths default to the module globals READ AT CALL TIME, not as
    argument defaults: a default is bound once at import, which would
    make the journal paths impossible to redirect (tests, a sandboxed
    instance, a data_instance run) and would quietly read the wrong
    file the moment anything repointed them.
    """
    trades_path = COMPLETED_TRADES_PATH if trades_path is None else trades_path
    fills_path = REALISED_FEES_PATH if fills_path is None else fills_path
    records = []
    for row in _read_jsonl(trades_path):
        legs = row.get("fees_realised")
        if isinstance(legs, dict):
            for name, leg in legs.items():
                records.append(_leg_row(row, leg, name))
    # 2026-10-04: exclude fixture legs. Provenance above already
    # rejects anything the exchange did not price; this catches what
    # survives that but is still scaffolding -- the $0.10 and $60.00
    # round-number legs that made the measured tier claim the account
    # pays 22x the modelled rate.
    #
    # PER LEG, not per row: a row carries one leg per side of the round
    # trip and each leg has its own notional, so judging the row by
    # whichever leg came first let $0.10 test legs through whenever the
    # row also held a larger one. The tier is computed per leg, so that
    # is where the judgement belongs.
    from learning.journal_hygiene import is_fixture_leg

    for row in _read_jsonl(fills_path):
        # Only a commission the EXCHANGE reported may set a fee tier
        # (2026-10-04). Paper-engine fills carry provenance
        # "paper_engine": their commission was derived from
        # config/instruments, so their ratio to the model is 1.0 by
        # construction and averaging them in can only ever reproduce
        # the assumption. Rows written before provenance existed carry
        # no field at all -- we cannot prove where they came from, and
        # an unverifiable number must not calibrate a cost model, so
        # they are excluded too. The tier then stays honestly
        # unmeasured, at list price, until a real fill exists.
        if row.get("provenance") != "exchange":
            continue
        legs = row.get("legs")
        if isinstance(legs, dict):
            for name, leg in legs.items():
                bad, _reason = is_fixture_leg(leg)
                if bad:
                    continue
                records.append(_leg_row(row, leg, name))
        elif row.get("realised_rate") is not None:
            bad, _reason = is_fixture_leg(row)
            if not bad:
                records.append(_leg_row(row, row, row.get("leg") or "fill"))
    records = [r for r in records if r["realised_rate"] is not None]
    # Marked rather than deleted outright, so the exclusion is
    # inspectable on the row instead of being an invisible filter.
    kept = []
    for record in records:
        if _offer_waived(record):
            record["offer_waived"] = True
            record["reason"] = OFFER_WAIVED_REASON
            continue
        kept.append(record)
    return kept


OFFER_WAIVED_REASON = "scalper_offer_waived_closing_fee"


def _offer_waived(row):
    """Did the Scalper Offer -- not a fee tier -- produce this zero?

    Under the offer the exchange really does bill 0.0 on a closing
    fill. That is an honest measurement of the PROMOTION, and it is the
    single most corrupting row this aggregator could admit: averaging
    zero-commission closes in would discover that the account pays
    nothing at all, and ``measured_discount()`` would then apply ~100%
    off the ENTRY leg too, where the offer does nothing.

    So an exit leg is dropped when, and only when, all four hold:

    * the account is actually enrolled (``scalper_offer_active()``) --
      otherwise a genuine zero-commission bug stays visible;
    * the leg is a CLOSING leg, named by the same LEG_* vocabulary the
      fee schedule uses, not by a substring guess;
    * the model expected a real charge (modelled_rate > 0), so a leg
      that was already free is not double-counted as waived;
    * the exchange billed exactly nothing.

    Entry legs are untouched and remain fully measurable: that is where
    the tier lives now, and it is unaffected by the offer.
    """
    if not scalper_offer_active():
        return False
    if str(row.get("leg") or "").strip().lower() != LEG_EXIT:
        return False
    modelled = row.get("modelled_rate")
    realised = row.get("realised_rate")
    if modelled is None or realised is None:
        return False
    if float(modelled) <= 0.0:
        return False
    return float(realised) <= 0.0


def _leg_row(parent, leg, name):
    """One normalised leg row, or a row with a reason and no rate."""
    leg = leg or {}
    reason = leg.get("reason")
    role = ""
    for fill in leg.get("fills") or []:
        if str(fill.get("role") or "").lower():
            role = str(fill.get("role")).lower()
            break
    return {
        "leg": name,
        "role": role,
        "symbol": parent.get("symbol"),
        "time": parent.get("time") or parent.get("timestamp"),
        "realised_rate": _number(leg.get("realised_rate")),
        "modelled_rate": _number(leg.get("modelled_rate")),
        "ratio": _number(leg.get("realised_over_modelled")),
        "notional": _number(leg.get("notional_total_usd")),
        "commission_total": _number(leg.get("commission_total")),
        "fills": len(leg.get("fills") or []),
        "reason": reason,
        "offer_waived": False,
    }


def _weighted(legs, key):
    """Notional-weighted mean of ``key`` across legs that have it."""
    weighted = total = 0.0
    for leg in legs:
        value = leg.get(key)
        weight = leg.get("notional") or 0.0
        if value is None or weight <= 0:
            continue
        weighted += value * weight
        total += weight
    return (weighted / total) if total else None


def _tier_of(legs, label):
    """Like-for-like tier over a set of legs, plus its sufficiency."""
    notional = sum((leg["notional"] or 0.0) for leg in legs)
    fills = sum(leg["fills"] for leg in legs)
    realised = _weighted(legs, "realised_rate")
    modelled = _weighted(legs, "modelled_rate")
    out = {
        "label": label,
        "legs": len(legs),
        "fills": fills,
        "notional_usd": round(notional, 2) if notional else 0.0,
        "realised_rate": realised,
        "modelled_rate": modelled,
        "ratio": (realised / modelled) if (realised and modelled) else None,
        "implied_discount": None,
        "drift_bps": None,
        "sufficient": False,
        "reason": None,
    }
    if realised is None or modelled is None:
        out["reason"] = "no_measured_legs"
        return out
    out["implied_discount"] = 1.0 - (realised / modelled)
    out["drift_bps"] = round((realised - modelled) * 10000.0, 3)
    if len(legs) < MIN_LEGS_FOR_TIER or fills < MIN_FILLS_FOR_TIER:
        out["reason"] = (
            f"insufficient sample ({len(legs)} legs / {fills} fills, "
            f"need {MIN_LEGS_FOR_TIER} / {MIN_FILLS_FOR_TIER})"
        )
        return out
    out["sufficient"] = True
    return out


def effective_fee_tier(records=None):
    """The measured tier, split like-for-like by fill role.

    ``taker`` is the number to set the configured fee tier from: it is
    the discount the exchange applies to a TAKER fill, measured against
    the modelled taker rate. ``maker`` is the same for maker fills.
    ``ratio_all`` mixes them and is reported only to show the combined
    drag — it is NOT a tier, and it is labelled ``mixed`` for that
    reason.

    Every rate is notional-weighted. ``sufficient`` is False until both
    the leg and fill floors are met, and no caller may promote a
    sample below them into a configured value.
    """
    records = collect_records() if records is None else records
    taker_legs = [r for r in records if r["role"] == "taker"]
    maker_legs = [r for r in records if r["role"] == "maker"]
    unknown = [
        r for r in records if r["role"] not in ("taker", "maker")
    ]
    taker = _tier_of(taker_legs, "taker_like_for_like")
    maker = _tier_of(maker_legs, "maker_like_for_like")
    mixed = _tier_of(records, "mixed_not_a_tier")

    notional = sum((r["notional"] or 0.0) for r in records)
    maker_notional = sum((r["notional"] or 0.0) for r in maker_legs)
    reasons = {}
    for leg in records:
        if leg.get("reason"):
            reasons[leg["reason"]] = reasons.get(leg["reason"], 0) + 1

    return {
        "measured": taker["sufficient"],
        "taker": taker,
        "maker": maker,
        "ratio_all": mixed["ratio"],
        "legs": len(records),
        "fills": sum(r["fills"] for r in records),
        "notional_usd": round(notional, 2) if notional else 0.0,
        "maker_notional_usd": round(maker_notional, 2) if maker_notional else 0.0,
        "unlabelled_legs": len(unknown),
        "reasons": reasons,
        "minimum_legs": MIN_LEGS_FOR_TIER,
        "minimum_fills": MIN_FILLS_FOR_TIER,
    }


def measured_discount():
    """The measured taker discount, or None when it is not earned yet.

    None is the whole point: a caller that gets None must keep its
    configured value rather than substitute 0.0, because 0.0 means
    "measured: no discount" and conflating the two is the error this
    project keeps refusing to make.
    """
    tier = effective_fee_tier()
    if not tier["measured"]:
        return None
    discount = tier["taker"]["implied_discount"]
    if discount is None:
        return None
    # A measured "discount" above 100% means fees exceeded the model,
    # not that the account pays nothing; clamp so the discount stays a
    # fraction and can never manufacture a negative fee.
    return max(0.0, min(discount, 0.99))


def maker_share(records=None):
    """Measured maker-versus-taker mix, by notional.

    CAVEAT, AND IT MATTERS: this is the share of FILLED notional that
    was maker. A rest that times out never appears in the journal at
    all, so this can only ever OVERSTATE the probability that a
    placed rest fills as maker. It is an upper bound on p, not an
    estimate of it.

    `decision/decision_engine.py` therefore uses it only when the
    operator has not pinned a probability, and never as a reason to
    widen the stop floor beyond what this number supports.
    """
    records = collect_records() if records is None else records
    total = sum((r["notional"] or 0.0) for r in records)
    maker = sum(
        (r["notional"] or 0.0) for r in records if r["role"] == "maker"
    )
    fills = sum(r["fills"] for r in records)
    maker_fills = sum(r["fills"] for r in records if r["role"] == "maker")
    out = {
        "fills": fills,
        "maker_fills": maker_fills,
        "notional_usd": round(total, 2) if total else 0.0,
        "maker_notional_usd": round(maker, 2) if maker else 0.0,
        "share": (maker / total) if total else None,
        "share_by_fills": (maker_fills / fills) if fills else None,
        "sufficient": False,
        "reason": None,
        "minimum_fills": MIN_FILLS_FOR_MAKER_SHARE,
    }
    if not total:
        out["reason"] = "no_measured_notional"
        return out
    if fills < MIN_FILLS_FOR_MAKER_SHARE:
        out["reason"] = (
            f"insufficient sample ({fills} fills, "
            f"need {MIN_FILLS_FOR_MAKER_SHARE})"
        )
        return out
    out["sufficient"] = True
    return out


def measured_fill_probability():
    """The maker fill probability the journal supports, or None.

    None means "not measured yet" and every caller keeps whatever it
    was configured with. It is deliberately not 0.0: 0.0 is a real
    answer (no rest ever fills) and is also today's default, so
    returning it for "no data" would make a measurement that never
    happened indistinguishable from a measurement of zero.
    """
    share = maker_share()
    if not share["sufficient"] or share["share"] is None:
        return None
    return max(0.0, min(float(share["share"]), 1.0))


def drift_rows(records=None, limit=40):
    """Recent legs newest-last, for the terminal's drift table.

    Each row is one measured leg: realised vs modelled in bps. This is
    the evidence behind the tier, so the panel can show a number and
    the rows that produced it rather than a bare verdict.
    """
    records = collect_records() if records is None else records
    rows = []
    for leg in records[-limit:]:
        realised = leg["realised_rate"]
        modelled = leg["modelled_rate"]
        rows.append({
            "time": leg["time"],
            "symbol": leg["symbol"],
            "leg": leg["leg"],
            "role": leg["role"] or "?",
            "realised_bps": (
                round(realised * 10000.0, 3) if realised is not None else None
            ),
            "modelled_bps": (
                round(modelled * 10000.0, 3) if modelled is not None else None
            ),
            "drift_bps": (
                round((realised - modelled) * 10000.0, 3)
                if (realised is not None and modelled is not None)
                else None
            ),
        })
    return rows