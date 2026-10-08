"""
Maker-fill calibration audit: realised fill rate vs assumed probability.

THE GAP THIS FILLS (2026-10-04, item [1] of
docs/IMPLEMENTATION_PLAN_2026_10_04.md)
-----------------------------------------------------------
`decision/risk/maker_entry.py` decides whether to ATTEMPT a maker entry, and
`decision/risk/touch_probability.py` models P(reaching the target before the
stop) under drifted Brownian motion. Neither has ever been checked against
what actually happened. A probability that is never compared to an outcome
is an assumption with a decimal point on it.

So this reads the corpus, pairs each candidate's ASSUMED probability with its
OBSERVED outcome, bins by assumed probability, and reports the realised rate
in each bin.

WHY EVERY BIN CARRIES A WILSON INTERVAL
---------------------------------------
At these sample sizes a bare percentage is a trap. A bin with 6 samples that
happens to be 5/6 reads as "83% fill rate" and means nothing. The interval
is what makes two bins comparable, and what stops a small favourable bin
from being reported as a finding.

CALIBRATION IS A FINDING, NOT A PASS/FAIL
------------------------------------------
If realised rate does not rise with assumed probability, that is the most
valuable thing this tool can output — it means the probability model is
inverted or uninformative, and no amount of tuning the maker policy fixes
that. So non-monotonicity is REPORTED, not suppressed.

WHAT THIS IS NOT
----------------
This measures whether the MODEL is calibrated against historical outcomes.
It does NOT measure realised exchange fill rate — that is a property of the
live order book and can only come from real fills. The distinction is
carried in the output as `measures: "model_calibration"`.

NO POST-OUTCOME LEAKAGE INTO THE ASSUMED PROBABILITY
----------------------------------------------------
The probability is computed from ENTRY-TIME geometry and entry-time
volatility only. `mfe_r`/`mae_r`/`bars`/`outcome` are used to determine
what HAPPENED, never what was predicted.
"""

from __future__ import annotations

import math

# Probability bin edges, fixed before looking at results.
BIN_EDGES = (0.0, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0001)

# Wilson interval z for ~95%.
Z = 1.96

# Below this many samples a bin is reported but excluded from the
# monotonicity verdict. A 3-sample bin cannot establish a trend.
MIN_BIN_FOR_VERDICT = 20


def wilson_interval(successes, total, z=Z):
    """Wilson score interval for a binomial proportion.

    Returns (low, high), or None when `total` is 0. Chosen over the normal
    approximation because it stays inside [0,1] and behaves sensibly at
    small n, which is exactly the regime every bin here lives in.
    """
    if total <= 0:
        return None
    p = successes / total
    denominator = 1.0 + (z * z) / total
    centre = p + (z * z) / (2.0 * total)
    spread = z * math.sqrt(
        (p * (1.0 - p) + (z * z) / (4.0 * total)) / total
    )
    return (
        max(0.0, (centre - spread) / denominator),
        min(1.0, (centre + spread) / denominator),
    )


def bin_index(probability):
    """Which bin a probability falls in, or None if out of range."""
    try:
        value = float(probability)
    except (TypeError, ValueError):
        return None
    if not (value == value) or value < 0.0 or value > 1.0:
        return None
    for index in range(len(BIN_EDGES) - 1):
        if BIN_EDGES[index] <= value < BIN_EDGES[index + 1]:
            return index
    return None


def usable_geometry(side, entry, target, stop):
    """Is this geometry one where the probability is meaningful at all?

    FIXED 2026-10-04. `audit_rows` originally discarded any probability of
    exactly 0.5, treating it as `touch_probability`'s "inputs unusable"
    sentinel. But 0.5 is ALSO the correct martingale limit for SYMMETRIC
    barriers — a 1:1 reward:risk setup with no drift. That is one of the
    most common geometries in the corpus, and filtering on the value
    silently discarded all of them.

    So validity is decided on the GEOMETRY, never on the resulting number:
    a probability is usable when the target and stop are strictly on the
    correct sides of entry. That is the same condition
    `touch_probability` itself uses to decide it cannot answer, so the two
    agree by construction.
    """
    side = str(side or "").upper()
    if side not in ("BUY", "SELL"):
        return False
    try:
        entry = float(entry)
        target = float(target)
        stop = float(stop)
    except (TypeError, ValueError):
        return False
    if not all(v == v for v in (entry, target, stop)):
        return False
    if side == "BUY":
        return target > entry > stop
    return stop > entry > target


def bins_from_pairs(pairs):
    """Aggregate (probability, filled) pairs into binned calibration.

    `pairs` is a list of (assumed_probability, filled_bool). Returns a list
    of bin dicts sorted by assumed probability.
    """
    buckets = {}
    for probability, filled in pairs:
        index = bin_index(probability)
        if index is None:
            continue
        bucket = buckets.setdefault(
            index, {"hits": 0, "total": 0, "prob_sum": 0.0}
        )
        bucket["total"] += 1
        bucket["hits"] += 1 if filled else 0
        bucket["prob_sum"] += float(probability)

    out = []
    for index in sorted(buckets):
        bucket = buckets[index]
        total = bucket["total"]
        hits = bucket["hits"]
        interval = wilson_interval(hits, total)
        out.append({
            "bin": index,
            "low": BIN_EDGES[index],
            "high": BIN_EDGES[index + 1],
            "n": total,
            "hits": hits,
            "realised_rate": hits / total,
            "realised_low": interval[0] if interval else None,
            "realised_high": interval[1] if interval else None,
            "mean_assumed": bucket["prob_sum"] / total,
            "usable_for_verdict": total >= MIN_BIN_FOR_VERDICT,
        })
    return out


def calibration_verdict(bins):
    """Is the assumed probability informative?

    Compares realised rates across the usable bins using their Wilson
    intervals: requires a non-decreasing trend AND the first and last
    usable bins to have DISJOINT intervals.

    Non-monotonicity returns False WITH a reason. It is never smoothed into
    a pass — an inverted probability model is the single most important
    thing this audit can discover.
    """
    usable = [b for b in bins if b["usable_for_verdict"]]
    if len(usable) < 2:
        return {
            "verdict": False,
            "reason": (
                f"only {len(usable)} bin(s) with n >= {MIN_BIN_FOR_VERDICT}; "
                f"calibration cannot be established from this sample"
            ),
            "monotonic": None,
            "usable_bins": len(usable),
        }

    rates = [b["realised_rate"] for b in usable]
    monotonic = all(
        rates[i] <= rates[i + 1] + 1e-12 for i in range(len(rates) - 1)
    )

    first, last = usable[0], usable[-1]
    separated = (
        first["realised_high"] is not None
        and last["realised_low"] is not None
        and first["realised_high"] < last["realised_low"]
    )

    if not monotonic:
        return {
            "verdict": False,
            "reason": (
                "realised rate does NOT increase with assumed probability: "
                f"{[round(r, 4) for r in rates]}. The probability model is "
                "uninformative or inverted on this data — this is a "
                "FINDING about the model, not a gap in the data."
            ),
            "monotonic": False,
            "usable_bins": len(usable),
        }
    if not separated:
        return {
            "verdict": False,
            "reason": (
                "trend is non-decreasing but the first and last usable "
                "bins have OVERLAPPING intervals "
                f"({first['realised_low']:.3f}-{first['realised_high']:.3f} "
                f"vs {last['realised_low']:.3f}-{last['realised_high']:.3f}); "
                "the assumed probability is not resolved at this sample size"
            ),
            "monotonic": True,
            "usable_bins": len(usable),
        }
    return {
        "verdict": True,
        "reason": (
            f"realised rate rises with assumed probability across "
            f"{len(usable)} usable bins and the extremes' intervals are "
            "disjoint"
        ),
        "monotonic": True,
        "usable_bins": len(usable),
    }


def audit_rows(rows, symbol=None, sigma_of=None):
    """Build (assumed, filled) pairs from corpus rows and audit them.

    `rows` are research-candidate rows. Each must carry `side`, `entry`,
    `target`/`tp_fraction`, `stop`/`stop_fraction` and `outcome`.

    The ASSUMED probability comes from `touch_probability`, computed from
    entry-time geometry and an entry-time volatility only. `outcome` is
    used solely to say what happened.

    A row whose probability cannot be computed is COUNTED and reported, not
    silently skipped — a corpus that produced 5,000 usable rows out of
    5,400 is a different situation from one that produced 5,000 of 5,000.
    """
    from decision.risk.touch_probability import touch_probability

    pairs = []
    skipped = 0
    for row in rows:
        if symbol and row.get("symbol") != symbol:
            continue
        outcome = row.get("outcome")
        if outcome not in ("target", "stop"):
            continue

        entry = row.get("entry")
        stop_price = row.get("stop")
        if entry is None or stop_price is None:
            skipped += 1
            continue
        # Target may be given as an absolute price or a fraction.
        target = row.get("target")
        if target is None:
            fraction = row.get("tp_fraction")
            if fraction is None:
                skipped += 1
                continue
            try:
                target = float(entry) * (1.0 + float(fraction))
            except (TypeError, ValueError):
                skipped += 1
                continue

        sigma = 0.0
        if sigma_of is not None:
            sigma = sigma_of(row) or 0.0

        # Validity is decided on the GEOMETRY, not on the probability
        # value — see `usable_geometry`. Filtering on `probability == 0.5`
        # would discard every symmetric 1:1 setup, which is the martingale
        # answer rather than an unusable input.
        if not usable_geometry(row.get("side"), entry, target, stop_price):
            skipped += 1
            continue

        probability = touch_probability(
            row.get("side"), entry, target, stop_price, mu=0.0, sigma=sigma,
        )
        pairs.append((probability, outcome == "target"))

    bins = bins_from_pairs(pairs)
    verdict = calibration_verdict(bins)
    return {
        "symbol": symbol,
        "measures": "model_calibration",
        "not_a_measure_of": "realised exchange fill rate (needs real fills)",
        "n_pairs": len(pairs),
        "skipped": skipped,
        "bins": bins,
        "verdict": verdict,
    }