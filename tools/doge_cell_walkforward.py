"""Causal walk-forward: is DOGE's edge real, or another in-sample mirage?

WHY THIS EXISTS
---------------
Measured 2026-10-11 on the rebuilt corpora, at REAL list-taker fee rates
(0.118% round trip, both symbols), the raw per-strategy signals separate
sharply:

    XRP  every cell net-NEGATIVE. Gross edge +0.009 to +0.059R -- the
         signal barely clears break-even before fees, which is why every
         XRP tuning lever tested today (geometry, confidence, stop-width,
         time-of-day, horizon, maker entry) failed to rescue it.

    DOGE gross edge 4-25x stronger. VWAP Reversion is net POSITIVE on
         the raw signal: n=1,360, WR 36.2%, gross +0.552R vs toll
         0.443R = +0.110R.

That makes DOGE the first cell this project has found whose SIGNAL --
not just its engine-gated trades -- clears the fee wall. Which is
exactly the kind of result that must not be believed on sight: the
confidence-inversion, the SELL+narrow hypothesis and the time-of-day
filter all looked equally real in sample and all failed causally today.

So this tool holds DOGE's cells to the repo's own standard (the FVG S-3
causal walk-forward), with the same materiality floor that caught the
vacuous +0.0133R PASS earlier today.

  * rows are time-ordered by entry;
  * an EXPANDING train prefix picks the best cell using only the past;
  * the pick is scored ONLY on the held-out block that follows;
  * PASS needs the mean held-out net R to beat a material floor AND the
    raw cell to clear break-even (25% WR at a 3:1 payoff) out of sample.

FEES: real per-symbol list-taker round trip from config.instruments.
Outcome R: +3 / -1 / 0, matching the corpus labeller.

Read-only.

Usage:
    python -X utf8 -m tools.doge_cell_walkforward
    python -X utf8 -m tools.doge_cell_walkforward --symbol DOGEUSD
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.instruments import fee_rate  # noqa: E402

PAYOFF = 3.0
FOLDS = 5
MIN_TRAIN = 400
MIN_OOS_ROWS = 100
MIN_MATERIAL_NET_R = 0.05   # the floor that caught the vacuous PASS
BREAKEVEN_WR = 0.25         # 3:1 payoff -> break-even at 25%


def _corpus_path(symbol, mode="swing"):
    return Path(f"data/research/candidates_{symbol}_{mode}.jsonl")


def _load(symbol, mode="swing"):
    path = _corpus_path(symbol, mode)
    rows = []
    if not path.exists():
        return rows
    with open(path, encoding="utf-8") as handle:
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


def _net_r(subset, rt):
    if not subset:
        return None
    out = []
    for r in subset:
        outcome = r.get("outcome")
        gross = PAYOFF if outcome == "target" else (
            -1.0 if outcome == "stop" else 0.0
        )
        out.append(gross - rt / float(r["stop_fraction"]))
    return statistics.mean(out)


def _wr(subset):
    if not subset:
        return 0.0
    return sum(1 for r in subset if r.get("outcome") == "target") / len(subset)


def walk_forward(rows, rt, folds=FOLDS):
    """Expanding, causal. Picks the best STRATEGY cell on train only."""
    n = len(rows)
    if n < folds * 200:
        return []
    by_strategy = defaultdict(list)
    for r in rows:
        by_strategy[str(r.get("strategy") or "?")].append(r)
    # only cells with enough mass to be scoreable
    viable = {s for s, rs in by_strategy.items() if len(rs) >= folds * 60}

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

        # Pick the cell on TRAIN ONLY, by mean net R (min 30 train rows).
        best_name, best_net = None, None
        train_by = defaultdict(list)
        for r in train:
            train_by[str(r.get("strategy") or "?")].append(r)
        for name in viable:
            subset = train_by.get(name) or []
            if len(subset) < 30:
                continue
            net = _net_r(subset, rt)
            if net is not None and (best_net is None or net > best_net):
                best_name, best_net = name, net

        if best_name is None:
            continue

        oos = [r for r in test if str(r.get("strategy") or "?") == best_name]
        results.append({
            "fold": k + 1,
            "cell": best_name,
            "train_net": best_net,
            "oos_n": len(oos),
            "oos_net": _net_r(oos, rt),
            "oos_wr": _wr(oos),
            "baseline_n": len(test),
            "baseline_net": _net_r(test, rt),
            "baseline_wr": _wr(test),
        })
    return results


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="DOGEUSD")
    ap.add_argument("--mode", default="swing")
    args = ap.parse_args(argv)

    rt = 2.0 * fee_rate(args.symbol, "taker")
    rows = _load(args.symbol, args.mode)

    print("=" * 78)
    print(f"{args.symbol} {args.mode.upper()} CELL WALK-FORWARD (causal, S-3 standard)")
    print("=" * 78)
    print(f"corpus rows                      : {len(rows)}")
    print(f"real taker round trip            : {rt:.6f} ({rt * 100:.4f}%)")
    print(f"whole-corpus net R / WR          : {_net_r(rows, rt):+.3f} / {_wr(rows) * 100:.1f}%")
    print()

    # Whole-corpus per-cell view (IN-SAMPLE, reference only).
    by = defaultdict(list)
    for r in rows:
        by[str(r.get("strategy") or "?")].append(r)
    print("  per-cell, whole corpus (IN-SAMPLE reference):")
    for name, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if len(rs) < 100:
            continue
        net = _net_r(rs, rt)
        print(f"    {name[:26]:26} n={len(rs):>6} WR={_wr(rs) * 100:5.1f}% "
              f"net={net:+.3f}R{'   <-- positive' if net and net > 0 else ''}")
    print()

    folds = walk_forward(rows, rt)
    if not folds:
        print("insufficient corpus to fold")
        return 1

    for f in folds:
        flag = "" if f["oos_n"] >= MIN_OOS_ROWS else "  <-- UNDERPOWERED"
        delta = (f["oos_net"] - f["baseline_net"]
                 if f["oos_net"] is not None and f["baseline_net"] is not None
                 else None)
        delta_s = f"{delta:+.3f}" if delta is not None else "  n/a"
        print(
            f"  fold {f['fold']}  train->{f['cell'][:20]:<20} "
            f"OOS_n={f['oos_n']:>5} net={f['oos_net'] if f['oos_net'] is None else round(f['oos_net'], 3):>7} "
            f"WR={f['oos_wr'] * 100:5.1f}%  baseline net="
            f"{f['baseline_net'] if f['baseline_net'] is None else round(f['baseline_net'], 3):>7} "
            f"({delta_s}){flag}"
        )
    print("-" * 78)

    adequate = [f for f in folds if f["oos_n"] >= MIN_OOS_ROWS
                and f["oos_net"] is not None]
    if adequate:
        mean_net = statistics.mean(f["oos_net"] for f in adequate)
        mean_wr = statistics.mean(f["oos_wr"] for f in adequate)
        pos = sum(1 for f in adequate if f["oos_net"] > 0)
        print(f"  adequately-powered folds         : {len(adequate)}/{len(folds)}")
        print(f"  mean OOS net (picked cell)       : {mean_net:+.4f}R")
        print(f"  mean OOS WR  (picked cell)       : {mean_wr * 100:.1f}%")
        print(f"  folds with positive OOS net      : {pos}/{len(adequate)}")
    print()
    print(f"  GATE: PASS requires mean OOS net >= {MIN_MATERIAL_NET_R}R on")
    print(f"        adequately-powered folds, a majority positive, and OOS WR")
    print(f"        above the {BREAKEVEN_WR * 100:.0f}% break-even for a 3:1 payoff.")
    print()

    verdict = "FAIL"
    if adequate and len(adequate) >= 3:
        mean_net = statistics.mean(f["oos_net"] for f in adequate)
        mean_wr = statistics.mean(f["oos_wr"] for f in adequate)
        pos = sum(1 for f in adequate if f["oos_net"] > 0)
        if (mean_net >= MIN_MATERIAL_NET_R and pos > len(adequate) / 2
                and mean_wr > BREAKEVEN_WR):
            verdict = "PASS"

    print(f"  BINDING VERDICT: {verdict}")
    print("=" * 78)

    if verdict == "PASS":
        print(
            "\nDOGE clears the bar that XRP could not: the picked cell keeps a\n"
            "materially positive net R OUT OF SAMPLE with win rate above the\n"
            "3:1 break-even. This is a genuine candidate for the real-money\n"
            "roster -- subject to the same engine-path verification (sizing,\n"
            "funding, liquidation constraints) every other cell needs before\n"
            "capital is committed."
        )
    else:
        print(
            "\nDOGE's in-sample edge did NOT survive causal walk-forward. Treat\n"
            "the +0.110R VWAP Reversion figure as selection on one archive,\n"
            "exactly like the three XRP hypotheses that failed today. Do not\n"
            "add DOGE to the real-money roster on this evidence."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
