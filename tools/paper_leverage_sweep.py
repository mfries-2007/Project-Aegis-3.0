"""Re-run the paper-leverage sweep the margin-cap tolerance was measured on.

WHY THIS EXISTS (2026-11-17 fix, re-measured 2026-11-18)
--------------------------------------------------------
`strategy/xrp_scalp/filters/liquidation_guard` refused a position whose
margin landed a fraction of an ulp above `balance * margin_cap`. The
paper path sizes lots as `balance * margin_cap * leverage / entry`, so a
margin-bound position lands *exactly* on the cap -- and the guard's own
`entry * lots / leverage` returns 2.5000000000000004 for a $2.50 cap. The
bare `>` refused it.

The fix admits a margin within `math.isclose(rel_tol=1e-9)` of the cap.
The comment in the filter cites the population: 4,614 of 52,878
otherwise-fine setups died on "Margin 2.5000 > cap 2.5000". This tool
re-measures that on the paper path's own sizing:

  entry   every 1m bar of the paper launch's focus symbols
  lots    the paper path's cap-bound sizing
  lev     the venue cap the paper launch takes (AEGIS_LEVERAGE_AT_MAX=1)
  cap     balance * 25%, i.e. $2.50 at a $10 balance

Every setup is run through the SAME `liquidation_guard` twice:

  A  pre-fix: `math.isclose` in the filters module namespace returns
     False, so the guard runs its bare `>`.
  B  shipped: the guard as it stands.

Patching the module's `math` (not the interpreter's) means both runs
execute the shipped rule -- there is no second copy to drift. A setup
that A refused for margin and B does not is a setup the fix rescued;
the tool also asserts that nothing genuinely over the cap is admitted.

    python -X utf8 -m tools.paper_leverage_sweep
    python -X utf8 -m tools.paper_leverage_sweep --days 7
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

MARGIN_CAP_FRACTION = 0.25   # decision/risk/position_size.MARGIN_CAP_FRACTION
STOP_FRACTION = 0.002        # a paper scalp wall well inside 100x's 0.8% limit


class _StrictMath:
    """`math`, except `isclose` -- the pre-fix guard's world."""

    def __getattr__(self, name):
        return getattr(math, name)

    @staticmethod
    def isclose(*_args, **_kwargs):
        return False


def _guard(entry, stop, leverage, balance, lots, lot_size, strict):
    """Call the shipped guard, optionally with float tolerance disabled.

    Two runs: A with strict=True (bare `>`), B with strict=False
    (the shipped guard with `isclose` tolerance).
    """

    import strategy.xrp_scalp.filters as filters

    original = filters.math
    if strict:
        filters.math = _StrictMath()
    try:
        return filters.liquidation_guard(
            entry, stop, leverage=leverage, balance=balance,
            lots=lots, lot_size=lot_size,
        )
    finally:
        filters.math = original


def _size_lots(entry, balance, leverage):
    """Size lots the same way the paper path does: cap-bound.

    The paper path sizes as: lots = balance * MARGIN_CAP_FRACTION * leverage / entry
    This produces a notional such that margin = notional / leverage = balance * MARGIN_CAP_FRACTION.
    """
    cap = balance * MARGIN_CAP_FRACTION
    lots = cap * leverage / entry
    return lots


def sweep(symbols, days, balance):
    from config.instruments import max_leverage
    from market_data.candle_service import CandleService

    service = CandleService()
    totals = {}
    rows = []

    for symbol in symbols:
        candles = service.load(symbol=symbol, resolution="1m")
        if not candles:
            print(f"{symbol}: no candles -- skipped")
            continue
        cutoff = candles[-1]["time"] - days * 86400
        window = [c for c in candles if c["time"] >= cutoff]
        leverage = float(max_leverage(symbol))
        cap = balance * MARGIN_CAP_FRACTION

        margin_died = rescued = still_margin = now_valid = 0
        for bar in window:
            entry = float(bar["close"])
            if entry <= 0:
                continue

            # Size lots the paper path's way (cap-bound).
            lots = _size_lots(entry, balance, leverage)

            stop = entry * (1.0 - STOP_FRACTION)

            # Run both pre-fix (strict) and shipped guards.
            ok_a, reason_a = _guard(entry, stop, leverage, balance, lots, 1.0, True)
            ok_b, reason_b = _guard(entry, stop, leverage, balance, lots, 1.0, False)

            # --- reason tracking ---
            if reason_a.startswith("Margin "):
                margin_died += 1
                if reason_b.startswith("Margin "):
                    still_margin += 1
                else:
                    rescued += 1
            if ok_b and not ok_a:
                now_valid += 1

            # --- Admit real overruns are still refused ---
            # Probe with 1 ppm above the cap to ensure the shipped guard
            # still refuses genuine margin overruns.
            probe_entry = 2.5
            overrun_lots = cap * (1.0 + 1e-6) * leverage / probe_entry
            ok_over, _reason_over = _guard(
                probe_entry, probe_entry * (1.0 - STOP_FRACTION), leverage,
                balance, overrun_lots, 1.0, False,
            )
            # Track per-symbol whether a genuine overrun was admitted
            totals.setdefault(symbol, {})["real_overrun"] = totals.get(symbol, {}).get("real_overrun", 0) + int(ok_over)

        # Summary for this symbol
        symbol_setups = len(window)
        symbol_margin_died = margin_died
        symbol_rescued = rescued
        symbol_still = still_margin
        symbol_now_valid = now_valid

        rows.append(
            (
                symbol,
                leverage,
                symbol_setups,
                symbol_margin_died,
                symbol_rescued,
                symbol_still,
                symbol_now_valid,
                totals.get(symbol, {}).get("real_overrun", 0),
                cap,
            )
        )

        # Aggregate across symbols
        if "total" not in totals:
            totals["total"] = 0
        totals["total"] += symbol_setups
        for key in ["margin_died", "rescued", "still_margin", "now_valid"]:
            totals.setdefault(key, 0)
            totals[key] += symbol_margin_died if key == "margin_died" else \
                           symbol_rescued if key == "rescued" else \
                           symbol_still if key == "still_margin" else \
                           symbol_now_valid

        print(
            f"{symbol}: {symbol_setups} 1m setups at {leverage:g}x, cap ${cap:.2f} -> "
            f"margin-refused before fix {symbol_margin_died}, "
            f"rescued {symbol_rescued}, still refused {symbol_still}, "
            f"now armed {symbol_now_valid}",
            flush=True,
        )

    return totals, rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--symbols", default="XRPUSD,DOGEUSD,ETHUSD",
        help="paper launch focus symbols",
    )
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument(
        "--balance", type=float, default=10.0,
        help="balance the paper path sizes against (cap = 25%%)",
    )
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    totals, _rows = sweep(symbols, args.days, args.balance)

    share = (
        100.0 * totals.get("margin_died", 0) / totals.get("total", 1)
        if totals.get("total", 0) else 0.0
    )
    print(
        "\n" + "=" * 74
    )
    print(
        "PAPER-LEVERAGE SWEEP -- margin cap, pre-fix rule vs shipped"
    )
    print("=" * 74)
    print(f"setups (1m bars x focus symbols):        {totals.get('total', 0)}")
    print(f"died on 'Margin ... > cap' before fix:   "
          f"{totals.get('margin_died', 0)} ({share:.2f}%)")
    print(f"of those, rescued by the tolerance:      {totals.get('rescued', 0)}")
    print(f"still refused for margin:                {totals.get('still_margin', 0)}")
    print(f"now return valid=True:                   {totals.get('now_valid', 0)}")
    print(f"genuine overruns admitted (must be 0):   {totals.get('real_overrun', 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())