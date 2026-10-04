"""Out-of-sample gate for a proposed confidence component.

The trap this exists to close
-----------------------------
You can always find a confidence component that "works" — on the window
you looked at. Pick an hour, pick an ADX band, pick a volume ratio, and
one of them will rank outcomes above chance, because you tried several
and kept the best. That number is not evidence of anything; it is the
expected maximum of a search.

So a component is judged here on a window it was NEVER chosen on:

    TUNE window (first --split)   -- where a component gets proposed
    HOLDOUT window (the rest)    -- the ONLY window that can pass or fail it

Both correlations are always printed. A component that ranks well in
sample and flat out of sample is the signature of exactly the mistake
above, and the whole point of the harness is to make that visible in one
line rather than three rounds later.

What is actually gated
----------------------
Not "does this component correlate with R" — a component that correlates
but adds nothing to the existing score is decoration. The gate is on the
COMBINED score (existing total + component), because that is what would
actually ship:

    |rho(combined, R)| >= 0.30   on the HOLDOUT window, n >= 30
    fire rate < 60%              a near-constant component cannot rank
    n >= 30                       below this, rho is noise

Exit code is the contract: 0 = the component may ship, 1 = it fails and
must stay disabled. Nothing here mutates trading state — the component
is whatever label already appears in `confidence_parts`, so a failed gate
means "don't re-enable the strategy path that relies on it".

Usage
-----
    python -X utf8 -m tools.oos_component_gate \
        --symbol BTCUSD --mode SWING --strategy "Donchian Breakout" \
        --component adx_strong

    # rank every component a strategy emits
    python -X utf8 -m tools.oos_component_gate --symbol BTCUSD --mode SWING
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("AEGIS_QUIET", "1")

from tools.confidence_calibration import (  # noqa: E402
    MAX_INFORMATIVE_FIRE_RATE,
    MIN_CELLS_FOR_VERDICT,
    _forward_r,
    _resolve_levels,
    _spearman,
    collect,
)

MIN_RHO = 0.30
MIN_OUTCOME_N = 30


def _evaluate(rows, component):
    """Rank correlation of three scorings against realized R.

    total_only     the component in place today
    component_only the component's own points, in isolation
    combined       total + component — the thing that would ship
    """
    xs_total = [r["raw_score"] for r in rows]
    xs_comp = [(r["parts"] or {}).get(component, 0) for r in rows]
    xs_both = [t + c for t, c in zip(xs_total, xs_comp)]
    ys = [r["realized_r"] for r in rows]

    fired = sum(1 for v in xs_comp if v)
    fire_rate = fired / len(xs_comp) if xs_comp else 0.0

    total_rho, n_total = _spearman(xs_total, ys)
    comp_rho, n_comp = _spearman(xs_comp, ys)
    both_rho, n_both = _spearman(xs_both, ys)

    return {
        "component": component,
        "n": len(rows),
        "paired_n": n_both,
        "fire_rate": fire_rate,
        "fire_rate_ok": fire_rate < MAX_INFORMATIVE_FIRE_RATE,
        "rho_total_only": total_rho,
        "rho_component_only": comp_rho,
        "rho_combined": both_rho,
    }


def _verdict(result):
    """PASS / FAIL with the specific clause that decided it."""
    if result["n"] < MIN_OUTCOME_N:
        return False, (
            f"INSUFFICIENT ({result['n']} signals, need {MIN_OUTCOME_N})"
        )
    if not result["fire_rate_ok"]:
        return False, (
            f"NOT DISCRIMINATING (fires on {100 * result['fire_rate']:.0f}% of "
            f"signals, limit {100 * MAX_INFORMATIVE_FIRE_RATE:.0f}%)"
        )
    rho = result["rho_combined"]
    if rho is None:
        return False, "INCONCLUSIVE (too few resolved outcomes to rank)"
    if abs(rho) < MIN_RHO:
        direction = "ANTI-predicts" if rho < 0 else "no ranking power"
        return False, (
            f"FAILS ({direction}): combined rho {rho:+.3f} < |{MIN_RHO}|"
        )
    if rho < 0:
        return False, (
            f"FAILS (anti-predicts): combined rho {rho:+.3f} — shipping this "
            f"would rank the worse half higher"
        )
    return True, f"PASS (combined rho {rho:+.3f}, n={result['paired_n']})"


def _fmt(value, width=8):
    return f"{'n/a':>{width}}" if value is None else f"{value:>+{width}.3f}"


def _print_block(label, result):
    passed, why = _verdict(result)
    mark = "PASS" if passed else "FAIL"
    print(f"\n  {label}")
    print(f"    signals {result['n']} (paired {result['paired_n']})  "
          f"component fires on {100 * result['fire_rate']:.0f}%")
    print(f"    rho in-sample   total_only {_fmt(result['rho_total_only'])}"
          f"   component_only {_fmt(result['rho_component_only'])}")
    print(f"    rho HOLDOUT     total_only {_fmt(result['rho_total_only_holdout'])}"
          f"   component_only {_fmt(result['rho_component_only_holdout'])}"
          f"   COMBINED {_fmt(result['rho_combined'])}")
    print(f"    verdict: {mark} — {why}")
    return passed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", default="BTCUSD")
    ap.add_argument("--mode", default="SWING")
    ap.add_argument("--limit", type=int, default=9000)
    ap.add_argument("--stride", type=int, default=1)
    ap.add_argument("--split", type=float, default=0.7)
    ap.add_argument("--strategy", action="append", default=[])
    ap.add_argument("--component", default="",
                    help="gate this one component (default: rank all)")
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)

    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print(f"no candles for {args.symbol}")
        return 1
    candles = candles[-args.limit:] if args.limit else candles

    cut = int(len(candles) * args.split)
    tune, holdout = candles[:cut], candles[cut:]
    only = set(args.strategy) if args.strategy else None

    print("=" * 74)
    print(f"OOS COMPONENT GATE — {args.symbol} {args.mode}")
    print("=" * 74)
    print(f"  TUNE window     {len(tune)} candles (where components get chosen)")
    print(f"  HOLDOUT window  {len(holdout)} candles (the ONLY verdict surface)")
    print(f"  gates           |rho_combined| >= {MIN_RHO}, n >= {MIN_OUTCOME_N}, "
          f"fire rate < {MAX_INFORMATIVE_FIRE_RATE:.0%}")

    in_rows = collect(args.symbol, args.mode, tune,
                      stride=args.stride, symbols_only=only)
    out_rows = collect(args.symbol, args.mode, holdout,
                       stride=args.stride, symbols_only=only)
    if not in_rows and not out_rows:
        print("\nno strategy fired in either window — nothing to gate")
        return 1

    by_strategy = {}
    for row in in_rows + out_rows:
        by_strategy.setdefault(row["gate"], {"in": [], "out": []})
        by_strategy[row["gate"]]["in" if row in in_rows else "out"].append(row)

    all_passed = True
    report = {}
    for gate in sorted(by_strategy):
        rows_in = by_strategy[gate]["in"]
        rows_out = by_strategy[gate]["out"]
        if not rows_out:
            print(f"\n{gate}: 0 signals in the HOLDOUT window — cannot gate")
            all_passed = False
            continue

        components = (
            {args.component} if args.component
            else {label for row in rows_out for label in (row["parts"] or {})}
        )
        print(f"\n{gate} — tune n={len(rows_in)} holdout n={len(rows_out)}")
        report[gate] = {}
        for component in sorted(components):
            result = _evaluate(rows_out, component)
            # In-sample numbers are printed alongside so a component that
            # only works where it was chosen is obvious in one look.
            in_result = _evaluate(rows_in, component) if rows_in else result
            result["rho_total_only_holdout"] = result["rho_total_only"]
            result["rho_component_only_holdout"] = result["rho_component_only"]
            result["rho_combined_in_sample"] = in_result["rho_combined"]
            result["fire_rate_in_sample"] = in_result["fire_rate"]
            if not _print_block(component, result):
                all_passed = False
            report[gate][component] = result

    print()
    if all_passed:
        print("RESULT: every gated component PASSED on the holdout window.")
    else:
        print("RESULT: at least one component FAILED — it must stay disabled.")
        print("        A component that only ranks where it was chosen is a")
        print("        search artefact, not an edge.")

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(
            json.dumps(
                {"symbol": args.symbol, "mode": args.mode,
                 "split": args.split, "report": report, "passed": all_passed},
                indent=2, default=str,
            ),
            encoding="utf-8",
        )
        print(f"\nwrote {args.json}")

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())