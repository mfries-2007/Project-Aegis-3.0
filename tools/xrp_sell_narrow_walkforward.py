"""Causal walk-forward: does the XRP SELL + narrow-stop hypothesis hold?

THE HYPOTHESIS (formed 2026-10-11, from TWO independent samples)
---------------------------------------------------------------
1. The fresh binary SWING export (38 trades) showed XRP Order Block
   SELL winning 57.1% (+16.20) while Order Block BUY lost (37.5%, -1.07).
2. The 16,478-candidate research corpus showed SELL-side candidates with
   a narrow stop (Q1, median ~0.30%) winning 36.9% against a 25.6%
   corpus average -- the only entry-time feature with a real spread.

Break-even for the corpus geometry (3:1 payoff) is 25%, so 36.9% would
be a genuine edge if it survives out of sample.

WHY THIS TOOL EXISTS ANYWAY
---------------------------
The confidence-inversion hypothesis looked equally good on the 38-trade
export (conf 70-80 won 58% vs 38% at 80-90) and turned out to be NOISE
on 16,478 rows (24.0-28.5%, flat). Two samples is not enough when both
are drawn from the same 35-day archive. So this hypothesis is held to
the repo's own standard -- the FVG S-3 causal walk-forward -- before a
single line of config is changed:

  * rows are time-ordered by entry;
  * an EXPANDING train prefix selects the filter using only the past;
  * the chosen filter is scored ONLY on the held-out block that follows;
  * a MATERIALITY floor (0.05R) rejects deltas that are technically
    positive but substantively noise -- the exact trap the first
    time-filter gate fell into before it was amended.

FEES: real list-taker round trip (0.118%), charged on notional and
converted to R against each candidate's stop. Outcome R: +3 / -1 / 0.

Read-only.

Usage:
    python -X utf8 -m tools.xrp_sell_narrow_walkforward
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CORPUS = Path("data/research/candidates_XRPUSD_swing.jsonl")

ROUND_TRIP = 0.00118
PAYOFF = 3.0

FOLDS = 5
MIN_TRAIN = 500
MIN_OOS_ROWS = 100
MIN_MATERIAL_DELTA_R = 0.05

# Candidate filters. Each is a predicate on one corpus row. Fixed grid,
# chosen BEFORE the walk-forward ran, so the verdict cannot be
# reverse-engineered from the result.
#
# The narrow-stop threshold is the corpus Q1 boundary (~0.30%) that the
# hypothesis names. The side filter is the other half. Both are tested
# alone and together so a null result on the combination is informative
# about which half (if any) carries the signal.
NARROW_STOP = 0.0035


def _sell(row):
    return str(row.get("side") or "").upper() == "SELL"


def _narrow(row):
    return (row.get("stop_fraction") or 0) < NARROW_STOP


FILTERS = {
    "everything": lambda row: True,
    "sell_only": _sell,
    "narrow_only": _narrow,
    "sell+narrow": lambda row: _sell(row) and _narrow(row),
    "buy_only": lambda row: str(row.get("side") or "").upper() == "BUY",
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
            if row.get("outcome") not in ("target", "stop", "unresolved"):
                continue
            if not row.get("stop_fraction"):
                continue
            rows.append(row)
    rows.sort(key=lambda r: r.get("time") or 0)
    return rows


def _net_r(subset):
    if not subset:
        return None
    out = []
    for r in subset:
        outcome = r.get("outcome")
        gross = PAYOFF if outcome == "target" else (
            -1.0 if outcome == "stop" else 0.0
        )
        out.append(gross - ROUND_TRIP / float(r["stop_fraction"]))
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
            subset = [r for r in train if pred(r)]
            if len(subset) < 30:
                continue
            net = _net_r(subset)
            if net is not None and (best_net is None or net > best_net):
                best_name, best_net = name, net

        if best_name is None:
            continue

        pred = FILTERS[best_name]
        oos = [r for r in test if pred(r)]
        results.append({
            "fold": k + 1,
            "filter": best_name,
            "train_net": best_net,
            "oos_n": len(oos),
            "oos_net": _net_r(oos),
            "oos_wr": _wr(oos),
            "baseline_n": len(test),
            "baseline_net": _net_r(test),
            "baseline_wr": _wr(test),
            # the hypothesis itself, scored OOS regardless of what the
            # train prefix picked -- so we see whether SELL+narrow holds
            # even if the selector chose something else.
            "hyp_n": len([r for r in test if _sell(r) and _narrow(r)]),
            "hyp_net": _net_r([r for r in test if _sell(r) and _narrow(r)]),
            "hyp_wr": _wr([r for r in test if _sell(r) and _narrow(r)]),
        })
    return results


def main():
    rows = _load()
    print("=" * 76)
    print("XRP SELL + NARROW-STOP WALK-FORWARD (causal, S-3 standard)")
    print("=" * 76)
    print(f"corpus rows                       : {len(rows)}")
    print(f"fees: list taker RT {ROUND_TRIP:.5f}; outcome +{PAYOFF}/-1/0")
    print(f"whole-corpus net R / WR           : {_net_r(rows):+.3f} / {_wr(rows) * 100:.1f}%")

    # The hypothesis scored on the whole corpus, for reference only.
    hyp_all = [r for r in rows if _sell(r) and _narrow(r)]
    print(f"SELL+narrow whole-corpus net R/WR : {_net_r(hyp_all):+.3f} / "
          f"{_wr(hyp_all) * 100:.1f}%  (n={len(hyp_all)}, IN-SAMPLE)")
    print()

    folds = walk_forward(rows)
    if not folds:
        print("insufficient corpus to fold")
        return 1

    for f in folds:
        flag = "" if f["oos_n"] >= MIN_OOS_ROWS else "  <-- UNDERPOWERED"
        print(
            f"  fold {f['fold']}  train->{f['filter']:<12} "
            f"OOS_n={f['oos_n']:>5} net={f['oos_net']:+.3f} WR={f['oos_wr'] * 100:5.1f}%  "
            f"baseline net={f['baseline_net']:+.3f} WR={f['baseline_wr'] * 100:5.1f}%  "
            f"[hyp SELL+narrow n={f['hyp_n']:>4} net={f['hyp_net'] if f['hyp_net'] is None else round(f['hyp_net'], 3)} "
            f"WR={f['hyp_wr'] * 100:5.1f}%]{flag}"
        )

    print("-" * 76)

    # Primary: the SELECTOR's chosen filter vs baseline, mean OOS delta.
    deltas = [f["oos_net"] - f["baseline_net"] for f in folds
              if f["oos_net"] is not None and f["baseline_net"] is not None]
    adequate = [f for f in folds if f["oos_n"] >= MIN_OOS_ROWS]
    if deltas:
        mean_delta = statistics.mean(deltas)
        pos = sum(1 for d in deltas if d > 0)
        print(f"  mean OOS delta (selector - baseline): {mean_delta:+.4f}R "
              f"over {len(deltas)} folds, {pos} positive")
        print(f"  adequately-powered folds (n>={MIN_OOS_ROWS})  : {len(adequate)}")

    # Secondary: the hypothesis scored OOS every fold, regardless of pick.
    hyp = [f for f in folds if f["hyp_n"] >= MIN_OOS_ROWS]
    if hyp:
        hyp_wr = statistics.mean(f["hyp_wr"] for f in hyp)
        hyp_net = statistics.mean(f["hyp_net"] for f in hyp if f["hyp_net"] is not None)
        base_wr = statistics.mean(f["baseline_wr"] for f in hyp)
        print(f"  SELL+narrow OOS (adequate folds)   : WR {hyp_wr * 100:.1f}% "
              f"vs baseline {base_wr * 100:.1f}%, net {hyp_net:+.3f}R "
              f"over {len(hyp)} folds")

    print()
    print("  GATE: PASS requires (a) mean OOS delta >= "
          f"{MIN_MATERIAL_DELTA_R}R, (b) a majority of folds positive,")
    print("        (c) >=3 adequately-powered folds, AND (d) the raw")
    print("        SELL+narrow hypothesis must itself clear break-even")
    print("        (25% WR at a 3:1 payoff) out of sample.")
    print()

    verdict = "FAIL"
    if deltas and len(adequate) >= 3:
        hyp_ok = bool(hyp) and statistics.mean(f["hyp_wr"] for f in hyp) > 0.25
        if (statistics.mean(deltas) >= MIN_MATERIAL_DELTA_R
                and pos > len(deltas) / 2 and hyp_ok):
            verdict = "PASS"

    print(f"  BINDING VERDICT: {verdict}")
    print("=" * 76)

    if verdict == "FAIL":
        print(
            "\nThe SELL + narrow-stop hypothesis does NOT survive causal\n"
            "walk-forward. It looked real on two samples drawn from the SAME\n"
            "35-day archive -- which is exactly how the confidence inversion\n"
            "fooled us earlier today. Do not wire it into the XRP config on\n"
            "this evidence."
        )
    else:
        print(
            "\nThe hypothesis holds out of sample. Wire the SELL + narrow-stop\n"
            "filter into the XRP entry gate as a HYPOTHESIS, keep this\n"
            "walk-forward attached, and re-verify on the next archive refresh."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
