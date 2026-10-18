"""Maker-entry break-even sweep over existing backtest exports.

Answers, today instead of in three months: **what fill rate would the
maker path have to hit for each cell to match always-taker, and for it
to turn net positive?**

Reads the per-trade records already written by every round into
`data/backtests/{SYMBOL}_{MODE}_latest.json` (`trade_summaries`) and
re-costs them under the Stage 2 model in backtesting/maker_model.py.
No backtest is re-run, no RNG is involved, and every number is a
function of trades that actually happened.

Usage:
    python -m tools.maker_sweep
    python -m tools.maker_sweep --per-strategy
    python -m tools.maker_sweep --min-trades 20
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backtesting.maker_model import (  # noqa: E402
    FILL_RATE_GRID,
    MAKER_ONLY,
    TAKE_IF_CROSSED,
    by_strategy,
    sweep,
)

EXPORT_GLOB = "data/backtests/*_latest.json"


def load_exports(pattern=EXPORT_GLOB):
    """symbol, mode -> trade list, from every available round export."""
    legs = []
    for path in sorted(glob.glob(pattern)):
        try:
            with open(path, encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            continue
        trades = payload.get("trade_summaries") or []
        if not trades:
            continue
        legs.append(
            {
                "label": f"{payload.get('symbol','?')}_{payload.get('mode','?')}",
                "symbol": payload.get("symbol"),
                "mode": payload.get("mode"),
                "trades": trades,
            }
        )
    return legs


def _pct(value):
    return f"{100.0 * value:6.1f}%"


def print_leg_table(leg, grid=FILL_RATE_GRID, policy=TAKE_IF_CROSSED):
    result = sweep(leg["trades"], grid=grid, policy=policy)
    econ = result["economics"]

    print("=" * 78)
    print(
        f"{leg['label']}  ({econ['trades']} trades)   "
        f"gross {econ['gross_pnl']:+.2f}   policy={policy}"
    )
    print("-" * 78)
    print(
        f"  always-taker net      {econ['taker_net']:+10.2f}   "
        f"expectancy {econ['taker_expectancy']:+.4f}/signal"
    )
    print(
        f"  maker-filled net (p=1) {econ['maker_case_net']:+10.2f}   "
        f"expectancy {econ['maker_case_expectancy']:+.4f}/signal"
    )
    print(
        f"  fee saved per trade    "
        f"{(econ['maker_case_net'] - econ['taker_net']) / max(econ['trades'], 1):+.4f}"
    )

    parity = result["parity_fill_rate"]
    if policy == MAKER_ONLY:
        if parity is None:
            verdict = (
                "  maker_only parity: NONE - no fill rate makes resting "
                "match taking"
            )
        elif parity <= 0:
            verdict = "  maker_only parity: already ahead at any fill rate"
        else:
            verdict = (
                f"  maker_only parity: needs fill rate >= {_pct(parity)} "
                "to match taking"
            )
        print(verdict)
    else:
        print(
            "  take_if_crossed: fee-only, so expectancy rises "
            "monotonically with the fill rate (p=0 == always-taker). "
            "The whole question is adverse selection."
        )

    maker_positive = econ["maker_case_expectancy"] > 0
    ceiling = econ["maker_case_net"]
    if maker_positive:
        print(
            f"  ceiling (p=1): {ceiling:+.2f} - the cell stays profitable "
            "at every fill rate"
        )
    else:
        print(
            f"  ceiling (p=1): {ceiling:+.2f} - still negative. NO fill "
            "rate rescues this cell; it needs a better SIGNAL, not "
            "cheaper fees."
        )

    rows = result["grid"]
    print("  sweep:   " + "".join(f"{_pct(g['p_fill']):>9}" for g in rows))
    print("  net:     " + "".join(f"{g['net']:>+9.2f}" for g in rows))
    print("  exp/trd: " + "".join(f"{g['expectancy']:>+9.4f}" for g in rows))
    return result


def print_strategy_table(legs, min_trades=20, policy=TAKE_IF_CROSSED):
    print()
    print("=" * 78)
    print("PER-STRATEGY (docs: promote per strategy, never globally)")
    print("=" * 78)
    print(
        f"{'strategy':<22}{'symbol':<10}{'n':>5}{'takerNet':>11}"
        f"{'makerNet':>11}{'parity':>9}  note"
    )

    rows = []
    for leg in legs:
        rows.extend(by_strategy(leg["trades"], policy=policy))

    for row in sorted(rows, key=lambda r: -(r["economics"]["maker_case_net"])):
        econ = row["economics"]
        parity = row["parity_fill_rate"]
        parity_text = _pct(parity) if parity and parity > 0 else "-"
        notes = []
        if not row["sufficient"]:
            notes.append(f"n<{min_trades}: no verdict")
        if econ["maker_case_expectancy"] <= 0:
            notes.append("maker case negative")
        print(
            f"{str(row['strategy'] or '?'):<22}{str(row['symbol'] or '?'):<10}"
            f"{econ['trades']:>5}{econ['taker_net']:>+11.2f}"
            f"{econ['maker_case_net']:>+11.2f}{parity_text:>9}  "
            f"{'; '.join(notes)}"
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--per-strategy",
        action="store_true",
        help="also break the numbers down per strategy",
    )
    parser.add_argument(
        "--min-trades",
        type=int,
        default=20,
        help="sample floor before a cell may carry a verdict "
             "(default 20, matching MIN_SAMPLE_FOR_VERDICT)",
    )
    parser.add_argument(
        "--policy",
        choices=[TAKE_IF_CROSSED, MAKER_ONLY],
        default=TAKE_IF_CROSSED,
        help=(
            "missed-rest policy. take_if_crossed (default) matches the "
            "doc's actual behaviour: a crossed level cancels the rest "
            "and takes at market, so maker entries are never worse on "
            "fees. maker_only treats a miss as a lost trade, which is "
            "the pessimistic bound."
        ),
    )
    parser.add_argument(
        "--pattern",
        default=EXPORT_GLOB,
        help="export glob (default %(default)s)",
    )
    args = parser.parse_args(argv)

    legs = load_exports(args.pattern)
    if not legs:
        print("No exports with trade_summaries found.")
        print("Run a backtest round first, or pass --pattern.")
        return 1

    results = [
        print_leg_table(leg, policy=args.policy) for leg in legs
    ]

    if args.per_strategy:
        print_strategy_table(
            legs, min_trades=args.min_trades, policy=args.policy
        )

    print()
    print("=" * 78)
    print("VERDICT")
    print("=" * 78)

    viable = [
        (leg, r)
        for leg, r in zip(legs, results)
        if r["economics"]["taker_expectancy"] > 0
        and r["economics"]["maker_case_net"] > r["economics"]["taker_net"]
    ]
    hopeless = [
        leg["label"]
        for leg, r in zip(legs, results)
        if r["economics"]["maker_case_net"] <= 0
    ]
    rescuable = [
        (leg, r)
        for leg, r in zip(legs, results)
        if r["economics"]["taker_expectancy"] < 0
        and r["economics"]["maker_case_net"] > 0
    ]

    print("Already profitable AND improvable by maker entries:")
    if viable:
        for leg, r in viable:
            e = r["economics"]
            pct = (
                100.0 * (e["maker_case_net"] - e["taker_net"])
                / abs(e["taker_net"])
                if e["taker_net"]
                else 0.0
            )
            print(
                f"  {leg['label']:<20} {e['taker_net']:+8.2f} -> "
                f"{e['maker_case_net']:+8.2f}  (+{pct:.0f}% at a 100% fill "
                "rate; scales linearly down to zero benefit)"
            )
    else:
        print("  none")

    if rescuable:
        print()
        print("Losing on taker but a maker fill could flip the sign:")
        for leg, r in rescuable:
            e = r["economics"]
            print(
                f"  {leg['label']:<20} {e['taker_net']:+8.2f} -> "
                f"{e['maker_case_net']:+8.2f}"
            )

    if hopeless:
        print()
        print(
            "NO fill rate helps - a maker-filled trade is itself "
            "unprofitable. These need a better signal, not cheaper fees:"
        )
        for label in hopeless:
            print(f"  {label}")

    print()
    print("Reminder: this sweep credits the FEE discount only. A maker")
    print("fill also enters at the limit price instead of the chased")
    print("market price, which improves R and would lower every")
    print("threshold shown - against adverse selection, which we cannot")
    print("measure without a real book. docs/MAKER_ENTRY_EXPERIMENT.md")
    print("still requires >=30 real filled rests per strategy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
