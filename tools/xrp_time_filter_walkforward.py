"""Causal walk-forward: does the XRP time-of-day / day-of-week filter hold?

WHY THIS EXISTS
---------------
The rebuilt XRP SWING corpus (16,478 candidates, captured 2026-10-11 after
fixing the ResearchRecorder `context` bug) showed the strongest context
signal is day_of_week (Q1 WR 36.0% vs Q4 25.3%, -10.7pp) and hour_utc
(+6.4pp). Those are IN-SAMPLE quartile splits on a single 50k-candle
archive.

The FVG S-3 work established this repo's standard for such a finding: an
in-sample filter that only clears break-even by a little "is exactly the
kind of edge that evaporates out of sample," and the gate that decides is
a CAUSAL walk-forward that picks the filter on the past and scores it on
the future it has not seen.

So this tool does exactly that for the time features:

  * rows are time-ordered by entry;
  * an EXPANDING train prefix chooses the best time filter (which hours /
    days to keep) using only the past;
  * the chosen filter is then scored on the held-out block;
  * the verdict is the mean held-out net R, with per-fold dispersion and
    a sample-adequacy floor so a single lucky block cannot carry it.

FEES are the real list-taker round trip (0.118%), charged on notional and
converted to R against each candidate's stop. Outcome R is +3 / -1 / 0
(target / stop / unresolved), matching the corpus labeller's convention.

Read-only.

Usage:
    python -X utf8 -m tools.xrp_time_filter_walkforward
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CORPUS = Path("data/research/candidates_XRPUSD_swing.jsonl")

# List taker round trip, both legs (config/instruments.py).
ROUND_TRIP = 0.00118

# The payoff the corpus geometry uses: 3R target, 1R stop.
PAYOFF = 3.0

# Walk-forward shape. Expanding train prefix, chronological, causal.
FOLDS = 5
MIN_TRAIN = 500          # a filter cannot be chosen on fewer rows than this
MIN_OOS_ROWS = 100       # sample-adequacy floor (the S-3 amendment lesson)

# MATERIALITY floor (added 2026-10-11 after the first run returned a
# vacuous PASS). The original gate only required mean OOS delta > 0,
# and it PASSed on +0.0133R -- a filter that moved a -0.42R signal by
# 1/75th of a risk unit. That is noise wearing a pass mark, and it is
# the exact failure the FVG S-3 amendment records when it rejected a
# "+0.0815R" PASS as vacuous. A filter that cannot clear this many R of
# out-of-sample improvement cannot pay for the overfitting risk it
# introduces, so the binding verdict now requires it.
MIN_MATERIAL_DELTA_R = 0.05

# Candidate filters, chosen on TRAIN only. Each is a predicate on the
# entry bar's UTC hour / weekday. Fixed grid, not fitted to the result.
def _hour_filter(lo, hi):
    return lambda ctx: lo <= int(ctx.get("hour_utc", 0)) < hi


def _day_filter(keep):
    # day_of_week in the corpus is 0=Monday .. 6=Sunday (datetime.weekday).
    return lambda ctx: int(ctx.get("day_of_week", 0)) in keep


FILTERS = {
    "all_hours": _hour_filter(0, 24),
    "hour_8_20": _hour_filter(8, 20),
    "hour_12_24": _hour_filter(12, 24),
    "hour_0_8": _hour_filter(0, 8),
    "euro_us": _hour_filter(6, 21),
    "weekdays": _day_filter({0, 1, 2, 3, 4}),
    "tue_thu": _day_filter({1, 2, 3}),
    "mon_fri": _day_filter({0, 4}),
}


def _load():
    rows = []
    if not CORPUS.exists():
        return rows
    with open(CORPUS, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            ctx = row.get("context")
            if not isinstance(ctx, dict):
                continue
            if row.get("outcome") not in ("target", "stop", "unresolved"):
                continue
            if not row.get("stop_fraction"):
                continue
            rows.append(row)
    rows.sort(key=lambda r: r.get("time") or 0)
    return rows


def _net_r(subset):
    """Mean net R per candidate: gross outcome R minus the fee toll."""
    if not subset:
        return None
    out = []
    for r in subset:
        outcome = r.get("outcome")
        gross = PAYOFF if outcome == "target" else (
            -1.0 if outcome == "stop" else 0.0
        )
        toll = ROUND_TRIP / float(r["stop_fraction"])
        out.append(gross - toll)
    return statistics.mean(out)


def _wr(subset):
    if not subset:
        return 0.0
    return sum(1 for r in subset if r.get("outcome") == "target") / len(subset)


def walk_forward(rows, folds=FOLDS):
    n = len(rows)
    if n < folds * 200:
        return []
    start = int(n * 0.40)
    end = int(n * 0.80)
    span = (end - start) / float(folds)
    results = []
    for k in range(folds):
        train_end = start + int(span * (k + 1))
        test_end = train_end + int(span)
        if test_end > n:
            break
        train = rows[:train_end]
        test = rows[train_end:test_end]
        if len(train) < MIN_TRAIN or not test:
            continue

        # Choose the filter on TRAIN ONLY, by mean net R.
        best_name, best_net = None, None
        for name, pred in FILTERS.items():
            subset = [r for r in train if pred(r.get("context") or {})]
            if len(subset) < 30:
                continue
            net = _net_r(subset)
            if net is not None and (best_net is None or net > best_net):
                best_name, best_net = name, net

        if best_name is None:
            continue

        pred = FILTERS[best_name]
        oos = [r for r in test if pred(r.get("context") or {})]
        baseline_oos = test
        results.append({
            "fold": k + 1,
            "filter": best_name,
            "train_n": len(train),
            "test_n": len(test),
            "train_net": best_net,
            "oos_n": len(oos),
            "oos_net": _net_r(oos),
            "oos_wr": _wr(oos),
            "oos_baseline_net": _net_r(baseline_oos),
            "oos_baseline_wr": _wr(baseline_oos),
        })
    return results


def main():
    rows = _load()
    print("=" * 74)
    print("XRP SWING TIME-FILTER WALK-FORWARD (causal, S-3 standard)")
    print("=" * 74)
    print(f"corpus rows with context : {len(rows)}")
    print(f"fees: list taker round trip {ROUND_TRIP:.5f}; outcome +{PAYOFF}/-1/0")
    print(f"whole-corpus net R (all candidates, no filter): {_net_r(rows):+.3f}")
    print(f"whole-corpus WR                                     : {_wr(rows) * 100:.1f}%")
    print()

    folds = walk_forward(rows)
    if not folds:
        print("insufficient corpus to fold — rebuild candidates_XRPUSD_swing.jsonl")
        return 1

    for f in folds:
        flag = "" if f["oos_n"] >= MIN_OOS_ROWS else "  <-- UNDERPOWERED"
        delta = None
        if f["oos_net"] is not None and f["oos_baseline_net"] is not None:
            delta = f["oos_net"] - f["oos_baseline_net"]
        delta_s = f"{delta:+.3f}" if delta is not None else "  n/a"
        print(
            f"  fold {f['fold']}  train->{f['filter']:<10} "
            f"train_net={f['train_net']:+.3f}  "
            f"OOS_n={f['oos_n']:>5}  WR={f['oos_wr'] * 100:5.1f}%  "
            f"net={f['oos_net']:+.3f}  vs baseline net={f['oos_baseline_net']:+.3f} "
            f"({delta_s}){flag}"
        )

    oos = [f["oos_net"] for f in folds if f["oos_net"] is not None]
    base = [f["oos_baseline_net"] for f in folds if f["oos_baseline_net"] is not None]
    delta = [f["oos_net"] - f["oos_baseline_net"] for f in folds
             if f["oos_net"] is not None and f["oos_baseline_net"] is not None]
    adequate = [f for f in folds if f["oos_n"] >= MIN_OOS_ROWS]
    pos = sum(1 for d in delta if d > 0)

    print("-" * 74)
    print(f"  folds                          : {len(folds)}")
    print(f"  folds with n>={MIN_OOS_ROWS:<4}               : {len(adequate)}")
    if delta:
        print(f"  mean OOS net (filtered)        : {statistics.mean(oos):+.4f}R")
        print(f"  mean OOS net (baseline, all)   : {statistics.mean(base):+.4f}R")
        print(f"  mean OOS DELTA (filter - base) : {statistics.mean(delta):+.4f}R")
        print(f"  folds where filter BEATS base  : {pos}/{len(delta)}")
    print()
    print("  GATE (amended 2026-10-11, materiality): the time filter must")
    print(f"        (a) beat the unfiltered baseline by >= {MIN_MATERIAL_DELTA_R}R")
    print("            on the mean held-out net R -- not merely > 0, because")
    print("            a +0.013R delta on a -0.42R signal is noise;")
    print("        (b) do so in a majority of folds; and")
    print("        (c) rest on >=3 adequately-powered folds.")
    print()

    verdict = "FAIL"
    material = (
        delta
        and statistics.mean(delta) >= MIN_MATERIAL_DELTA_R
    )
    if delta and adequate and len(adequate) >= 3:
        if material and pos > len(delta) / 2:
            verdict = "PASS"
    print(f"  mean OOS delta {statistics.mean(delta):+.4f}R vs required "
          f">= {MIN_MATERIAL_DELTA_R}R  -> "
          f"{'MATERIAL' if material else 'NOT MATERIAL'}")
    print(f"  BINDING VERDICT: {verdict}")
    print("=" * 74)

    if verdict == "FAIL":
        print(
            "\nThe time-of-day / day-of-week filter does NOT survive. Two independent\n"
            "readings say so:\n"
            "  * its mean out-of-sample advantage over trading everything is only\n"
            f"    {statistics.mean(delta):+.4f}R, far below the {MIN_MATERIAL_DELTA_R}R materiality floor,\n"
            "    so the -10.7pp in-sample day_of_week split was fitting one\n"
            "    archive, not the market; and\n"
            "  * BOTH the filtered and unfiltered signals sit near -0.42R net,\n"
            "    deep below break-even at list-taker fees.\n"
            "Do not wire it into the XRP config. This mirrors the FVG S-3 lesson:\n"
            "the raw XRP signal is at break-even BEFORE fees, so no time filter\n"
            "that merely reshuffles which candidates trade can clear the wall."
        )
    else:
        print(
            "\nThe time filter holds out of sample. Wire the winning filter into\n"
            "the XRP strategy gate as a HYPOTHESIS, re-verify on the next archive\n"
            "refresh, and keep the walk-forward gate attached to it."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
