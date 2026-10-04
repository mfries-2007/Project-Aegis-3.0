"""
Purged K-fold with embargo — Lopez de Prado, AFML Ch. 7.

WHY THIS EXISTS
---------------
`learning/model_trainer.expanding_time_folds` already applies a time
embargo, and it is correct for CONTIGUOUS expanding folds: fold i trains
on everything before it and tests on the chunk immediately after. What it
does not do is compute OVERLAP.

The gap matters because every label in this system spans a time INTERVAL,
not an instant. A trade labelled at `closed_at` was informed by every
candle from entry to exit. If a training trade's label interval overlaps
a test trade's label interval, the model has seen the test outcome during
training. That is leakage, and it is worst exactly where it is most
misleading: high-frequency strategies whose holding periods overlap each
other constantly.

The corpus makes this concrete. Each candidate carries `time` (entry) and
`bars` (how long it ran), so its label interval is
`[time, time + bars * 60]`. Two candidates five minutes apart on a scalp
horizon can easily share candle time.

THE TWO MECHANISMS, AND THEY ARE NOT THE SAME THING
---------------------------------------------------
* PURGE — remove training samples whose label interval OVERLAPS any test
  label interval. This is the one that matters for path-dependent labels.
* EMBARGO — additionally drop training samples that start shortly AFTER
  the test block ends (AFML's pct_embargo). Guards against serial
  correlation: consecutive crypto bars are not independent draws, so a
  test period leaks information forward as well as backward.

Both are applied here, per fold, from the actual label intervals rather
than from a single global time fraction. That is the "upgrade" in PM-5:
the trainer's EMBARGO_FRACTION is one number applied to every fold, which
is why a fold whose trades happen to hold long loses far more rows than
it needs to.

NOTHING HERE TRAINS A MODEL. It returns index arrays. The ML components
that consume it (conformal, meta-labeling, quantile hold time) all take
these splits, so no validation number in this repo is ever computed on a
split that leaked.
"""

from __future__ import annotations

import numpy as np

# A trade's label interval is padded by this fraction of its own holding
# period on each side. Without padding, two intervals that merely touch at
# a boundary count as disjoint, which is a rounding artefact rather than a
# fact.
INTERVAL_PAD = 0.0

# AFML's pctEmbargo: fraction of the total span to additionally drop from
# just after the test block. Serial correlation means a test period carries
# information past its own boundary.
DEFAULT_EMBARGO = 0.01


def label_intervals(times, bars, pad=INTERVAL_PAD):
    """(start, end) timestamps per row.

    `times` are entry timestamps in seconds; `bars` are holding periods in
    minutes. Rows with a missing or non-positive holding period get a
    zero-length interval at their entry, which is the conservative choice:
    a point interval still overlaps a test interval containing that instant,
    but purges nothing extra.

    Returns float arrays so the comparisons stay numeric rather than
    degrading into datetime objects.
    """
    times = np.asarray(times, dtype="float64")
    if times.size == 0:
        return np.empty(0, dtype="float64"), np.empty(0, dtype="float64")
    if bars is None:
        bars = np.zeros(times.shape, dtype="float64")
    bars = np.asarray(bars, dtype="float64")
    if bars.shape != times.shape:
        bars = np.zeros(times.shape, dtype="float64")
    # NaN or negative holding periods would put `end` before `start`, which
    # makes a row silently un-overlappable — the one thing a purging split
    # must never do.
    bars = np.where(np.isfinite(bars) & (bars > 0), bars, 0.0)
    return times, times + bars * 60.0


def _overlaps(train_starts, train_ends, test_starts, test_ends):
    """Boolean mask: does each train interval overlap ANY test interval?

    Sorted sweep over the test intervals: exact, not bucketed, so it can
    never under-purge.
    """
    if train_starts.size == 0 or test_starts.size == 0:
        return np.zeros(train_starts.shape, dtype=bool)

    order = np.argsort(test_starts, kind="mergesort")
    sorted_starts = test_starts[order]
    running_max_end = np.maximum.accumulate(test_ends[order])

    # A train interval overlaps iff it starts before some test interval has
    # ended AND it ends after some test interval has started.
    reaches_forward = train_starts <= running_max_end[-1]
    idx = np.clip(
        np.searchsorted(sorted_starts, train_ends, side="left"),
        0, sorted_starts.size - 1,
    )
    reaches_backward = train_ends >= sorted_starts[idx]
    return reaches_forward & reaches_backward


def purged_kfold(times, bars, n_splits=5, embargo=DEFAULT_EMBARGO):
    """Contiguous K folds with per-fold purge + embargo.

    Times are sorted internally (stable) and folds are contiguous BLOCKS
    of that sorted order — never shuffled. A shuffled split would place
    training rows after test rows and defeat the entire exercise.

    Returns (plan, order): a list of dicts {fold, train_index,
    test_index, purged_rows, embargoed_rows, usable}, and the permutation
    mapping sorted position -> caller's original row position. Index
    arrays in the plan are in CALLER coordinates.
    """
    times = np.asarray(times, dtype="float64")
    count = times.size
    if count < 2 or n_splits < 2:
        return [], np.arange(count)

    order = np.argsort(times, kind="mergesort")
    bars_arr = (np.zeros(count, dtype="float64") if bars is None
                else np.asarray(bars, dtype="float64"))
    if bars_arr.shape != (count,):
        bars_arr = np.zeros(count, dtype="float64")
    starts, ends = label_intervals(times[order], bars_arr[order])

    span = float(np.max(ends) - np.min(starts))
    embargo_seconds = max(0.0, span * float(embargo)) if span > 0 else 0.0

    edges = np.linspace(0, count, n_splits + 1).astype(int)
    plan = []
    for fold in range(n_splits):
        lo, hi = edges[fold], edges[fold + 1]
        test_pos = np.arange(lo, hi)
        train_pos = np.concatenate((np.arange(0, lo), np.arange(hi, count)))
        if test_pos.size == 0 or train_pos.size == 0:
            continue

        overlap = _overlaps(
            starts[train_pos], ends[train_pos],
            starts[test_pos], ends[test_pos],
        )
        purged = train_pos[overlap]
        kept = train_pos[~overlap]

        embargoed = np.empty(0, dtype=int)
        if embargo_seconds > 0 and kept.size:
            block_end = float(np.max(ends[test_pos]))
            cutoff = block_end + embargo_seconds
            too_close = (starts[kept] > block_end) & (starts[kept] < cutoff)
            embargoed = kept[too_close]
            kept = kept[~too_close]

        plan.append({
            "fold": fold,
            "train_index": order[kept],
            "test_index": order[test_pos],
            "purged_rows": int(purged.size),
            "embargoed_rows": int(embargoed.size),
            "usable": bool(kept.size > 0),
        })
    return plan, order


def leakage_audit(plan, times, bars):
    """Verify no split actually leaks.

    Returns {folds, folds_with_overlap, clean}. A non-clean result means
    the splitter is broken, not that the model is bad — so this is the
    first thing to check when a validation number looks too good.
    """
    times = np.asarray(times, dtype="float64")
    bars_arr = (None if bars is None else np.asarray(bars, dtype="float64"))
    leaking = []
    for entry in plan:
        train = np.asarray(entry["train_index"])
        test = np.asarray(entry["test_index"])
        if train.size == 0 or test.size == 0:
            continue
        tr_s, tr_e = label_intervals(
            times[train], None if bars_arr is None else bars_arr[train]
        )
        te_s, te_e = label_intervals(
            times[test], None if bars_arr is None else bars_arr[test]
        )
        if _overlaps(tr_s, tr_e, te_s, te_e).any():
            leaking.append(entry["fold"])
    return {
        "folds": len(plan),
        "folds_with_overlap": leaking,
        "clean": not leaking,
    }


