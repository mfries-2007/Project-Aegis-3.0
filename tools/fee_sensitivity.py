"""What effective fee rate would make the short side profitable?

WHY THIS EXISTS
---------------
The short-side verdict ("0 of 25 comparable geometry points are
profitable") was computed at Delta's LIST taker rate: 0.05% + 18% GST
= 0.059% per side, 0.118% round trip.

An account with a fee-discount tier pays less. The operator's account
page reports "Fees Discount" ~INR 250 and "Fees Saved" ~INR 257 against
140 trades. Both are RUPEE AMOUNTS, not a rate: a discount is only
saved / fees_at_list, and the page does not give the traded notional,
so those figures cannot be converted into a tier percentage. They are
evidence that some discount exists and no evidence how big it is. So
the verdict may have been computed against a fee the account never
actually pays, and should be re-derived rather than trusted.

For scale: the reversion ports would need 78.8% off the taker rate
(0.00472 x (1 - d) <= 0.0010) before the wall stopped refusing their
~0.1% stops. INR 250 over 140 trades is not a discount of that order,
so the short side is not waiting on a fee tier -- see the CAVEAT
below.

The rate that actually settles it is the realised one:
execution/realised_fees.py reads the commission Delta charges on each
fill. Feed that number here instead of guessing the tier.

METHOD
------
Sweep the effective round-trip fee across its plausible range and
re-score every geometry, reusing backtesting.geometry_sweep so the
outcomes are replayed forward against the real 1m archive -- the
same no-look-ahead evidence the original verdict rests on. Only the
fee changes.

The question is NOT "does a low fee help" (it obviously does). It is
"where is the breakeven fee", so the account's actual tier can be
checked against a number instead of a guess.

CAVEAT THAT MATTERS MORE THAN THE ANSWER
-----------------------------------------
A fee discount lowers the toll on EVERY trade. It does not change
whether a signal is any good. If the short side needs a 92% discount
to break even, that is not a fee problem -- it is an entry-signal
problem wearing a fee costume. This tool is here to find out which,
and to say so plainly.

Usage: python -X utf8 -m tools.fee_sensitivity
"""

import argparse
from collections import defaultdict

from backtesting.geometry_sweep import _Series, sweep
from config.instruments import fee_rate
from market_data.candle_service import CandleService

import tools.short_geometry_sweep as sgs

GRID = sgs.SHORT_GRID


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--rates", default="0.059,0.045,0.03,0.02,0.01,0.005",
                        help="effective per-side rate, percent (incl. GST)")
    parser.add_argument("--policy", default="taker")
    args = parser.parse_args(argv)

    shorts = [t for t in sgs.load_trades() if sgs.side_of(t) == "SHORT"]
    if not shorts:
        print("no stored short trades")
        return 1
    symbols = sorted({t["symbol"] for t in shorts})
    series = {}
    service = CandleService()
    for symbol in symbols:
        candles = service.load(symbol=symbol, resolution="1m")
        if candles:
            series[symbol] = _Series(candles)
    print(f"{len(shorts)} shorts, {len(series)} archives")

    rates = [float(r) for r in args.rates.split(",") if r.strip()]
    print("=" * 76)
    print("SHORT SIDE: breakeven effective fee")
    print("=" * 76)
    print(f"{'rate/side':>9} {'roundtrip':>11} {'best net':>10} {'best shape':>22} "
          f"{'profitable':>11}")
    print("-" * 76)

    # Patch the rate the sweep's fee schedule will read. Done through
    # the config module rather than a parameter because fee_schedule_
    # factory resolves it internally; patching is explicit and
    # restored below.
    import config.instruments as instruments
    original = instruments.fee_rate
    summary = {}

    for pct in rates:
        frac = pct / 100.0
        base = original("BTCUSD", args.policy)
        # Scale the real rate to the requested one, preserving the
        # GST loading the config already applies.
        scale = frac / base if base else 1.0

        def patched(symbol, order_type="taker", _s=scale):
            return original(symbol, order_type) * _s

        instruments.fee_rate = patched
        import backtesting.geometry_sweep as gs
        gs.fee_rate = patched
        try:
            result = sweep(shorts, series, grid=GRID, policy=args.policy,
                           horizon=720, min_resolved_fraction=0.80)
            points = result.get("comparable_points") or []
        finally:
            instruments.fee_rate = original
            gs.fee_rate = original

        if not points:
            print(f"{pct:>8.3f}% {'n/a':>11}   no comparable points")
            continue
        best = max(points, key=lambda p: p.get("net_avg_r", 0.0))
        n_pos = sum(1 for p in points if (p.get("net_avg_r") or 0) > 0)
        summary[pct] = (best.get("net_avg_r", 0.0), n_pos, len(points))
        shape = f"{best['stop_fraction'] * 100:.2f}% / {best['tp_r']}R"
        print(f"{pct:>8.3f}% {pct * 2:>10.3f}% {best.get('net_avg_r', 0.0):>9.4f}R "
              f"{shape:>22} {n_pos:>4}/{len(points):>4}")

    print("-" * 76)
    best_pct = min((p for p, v in summary.items() if v[0] > 0), default=None)
    print()
    if best_pct is None:
        top = max(summary.items(), key=lambda kv: kv[1][0]) if summary else None
        if top:
            print(f"  No tested fee makes the short side profitable. Best is "
                  f"{top[1][0]:+.4f}R")
            print(f"  at {top[0]:.3f}%/side.")
        print("  A fee discount does NOT rescue this side. The entries are the")
        print("  problem; cheaper fees only make the same losing trades cheaper.")
    else:
        print(f"  Short side turns profitable at {best_pct:.3f}%/side "
              f"({best_pct * 2:.3f}% round trip).")
        print(f"  List taker is 0.059%/side, so that is a "
              f"{(1 - best_pct / 0.059) * 100:.0f}% discount.")
        print("  Check this against the account's ACTUAL effective rate before")
        print("  treating the short side as viable.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())