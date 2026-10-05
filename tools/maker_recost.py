"""Re-cost a saved backtest export as if entries filled as MAKER.

Read-only measurement (2026-10-02). Takes the trade ledger already
written to data/backtests/<SYMBOL>_<MODE>_latest.json and re-prices
every trade's ENTRY leg at the instrument's maker rate instead of
taker, leaving the exit at taker (stops and targets are marketable by
construction, so a maker exit is not a live assumption).

Nothing here writes to an export or to the learning store — this is the
gate measurement that decided whether a maker-aware cost model was
worth building. It reads the ledger; it does not re-run a backtest.

    python -m tools.maker_recost
    python -m tools.maker_recost --symbol SOLUSD --mode SCALP
    python -m tools.maker_recost --fill-probability 0.7

Two effects are reported because they are separate decisions:

1. FEE SAVING — the cash the maker rate returns on the entry leg,
   scaled by maker_fill_probability. This is the arithmetic the user
   asked for.

2. FEE-WALL UNBLOCKING — a maker entry lowers the round-trip cost
   floor in decision/risk/fee_wall.py. Both floors are read from the
   gate itself via min_stop_fraction(), at the fill probability this
   run assumes: the entry is a rest that fills at maker with that
   probability and is cancelled and taken at taker otherwise, so its
   floor sits between the naive 2*maker figure and the taker figure
   rather than at either. Geometry that the fee wall currently refuses
   becomes tradable. Reported as the share of the
   ledger whose stop distance sits between the maker floor and the
   taker floor — i.e. trades that only exist *because* the wall blocks
   them today. This is the compounding benefit, and it is larger than
   the fee saving.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.instruments import (  # noqa: E402
    FEE_GST_MULTIPLIER,
    fee_rate,
    get_spec,
)

# THE GATE IS IMPORTED, NEVER RE-DERIVED.
#
# This file used to declare its own copy of FEE_TO_RISK_MAX and compute
# the floors as `2 * rate / FEE_TO_RISK_MAX`. That is a copy of the
# arithmetic in decision/risk/fee_wall.py, written from an older reading
# of it, and it had drifted: 2 x maker is cheaper than any real Delta
# schedule, so the "maker floor" this tool measured against was 0.1888%
# while the wall it claimed to be pricing actually rejects below 0.3304%.
# A measurement tool that disagrees with the gate it measures reports
# confident numbers about a wall nobody has.
#
# `min_stop_fraction` is re-exported by virtue of being imported here, so
# callers and tests can ask this module for the floor and get the gate's
# answer rather than a second opinion.
from decision.risk.fee_wall import (  # noqa: E402
    ENTRY_MAKER,
    FEE_TO_RISK_MAX,
    min_stop_fraction,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "backtests"

DEFAULT_LEGS = (
    ("SOLUSD", "SCALP"),
    ("DOGEUSD", "SCALP"),
)


def export_path(symbol, mode):
    return DATA_DIR / f"{symbol}_{mode}_latest.json"


def stop_distance(trade):
    """Absolute entry-to-stop distance in price units."""
    entry = float(trade["entry"])
    stop = float(trade["stop_loss"])
    return abs(entry - stop)


def stop_fraction(trade):
    entry = float(trade["entry"])
    if entry <= 0:
        return 0.0
    return stop_distance(trade) / entry


def recost(symbol, mode, fill_probability=1.0, path=None):
    """Re-price one export's ledger with a maker entry leg.

    Returns a dict of the before/after cash picture. Never raises on a
    missing export — returns None so a batch sweep can skip dormant
    symbols without a try/except at every call site.
    """
    path = path or export_path(symbol, mode)
    if not path.exists():
        return None

    export = json.loads(path.read_text(encoding="utf-8"))
    trades = export.get("trade_summaries") or []
    if not trades:
        return None

    taker = fee_rate(symbol, "taker")
    maker = fee_rate(symbol, "maker")

    reported_fees = float((export.get("summary") or {}).get("total_fees") or 0.0)
    ledger_fees = sum(float(t.get("total_fees") or 0.0) for t in trades)
    gross = sum(float(t.get("gross_pnl") or 0.0) for t in trades)

    # Entry-leg notional is the quantity-independent basis for the
    # saving; fees cancel exactly with size, so this is honest
    # arithmetic rather than a backtest guess.
    entry_notional = sum(
        float(t["entry"]) * float(t["quantity"]) for t in trades
    )
    saving_full = entry_notional * (taker - maker)
    saving = saving_full * fill_probability

    fees_taker = ledger_fees
    fees_maker = fees_taker - saving
    n = len(trades)

    # Fee-wall floors: the minimum stop distance, as a fraction of
    # price, that round-trip fees may occupy at 25% of risk.
    #
    # Asked of the gate itself, at the fill probability this run assumes,
    # rather than re-derived from the two fee rates. The maker leg is a
    # REST that fills at maker with probability p and is cancelled and
    # taken at taker otherwise, so its floor sits between the naive 2x
    # maker figure and the taker figure -- and it moves with p.
    taker_floor = min_stop_fraction(symbol)
    maker_floor = min_stop_fraction(
        symbol,
        entry_leg=ENTRY_MAKER,
        maker_fill_probability=fill_probability,
    )
    unblocked = sum(
        1 for t in trades if maker_floor <= stop_fraction(t) < taker_floor
    )
    below_maker = sum(1 for t in trades if stop_fraction(t) < maker_floor)

    return {
        "symbol": symbol,
        "mode": mode,
        "source": str(path),
        "trades": n,
        "gross_pnl": gross,
        "taker_rate": taker,
        "maker_rate": maker,
        "reported_total_fees": reported_fees,
        "ledger_total_fees": fees_taker,
        "recompute_delta": ledger_fees - reported_fees,
        "entry_notional": entry_notional,
        "saving_full": saving_full,
        "saving_at_fill": saving,
        "fill_probability": fill_probability,
        "net_taker": gross - fees_taker,
        "net_maker": gross - fees_maker,
        "expectancy_taker": (gross - fees_taker) / n,
        "expectancy_maker": (gross - fees_maker) / n,
        "fee_share_taker": _share(fees_taker, gross),
        "fee_share_maker": _share(fees_maker, gross),
        "taker_floor": taker_floor,
        "maker_floor": maker_floor,
        "wall_unblockable_trades": unblocked,
        "still_blocked_trades": below_maker,
        "verdict_changes": _verdict_changes(
            trades, gross, fees_taker, fees_maker,
            entry_notional, taker, maker, fill_probability,
        ),
        "by_strategy": _by_strategy(trades, taker, maker, fill_probability),
    }


def _share(fees, gross):
    if not gross:
        return None
    return 100.0 * fees / abs(gross)


def _verdict_changes(trades, gross, fees_taker, fees_maker,
                     entry_notional, taker, maker, fill_probability):
    """Does the maker rate flip a leg from 'reject' to 'ship'?

    The learning gate requires positive net expectancy per trade; a
    leg whose sign is negative only because of the entry fee is the
    exact case a maker entry rescues.

    breakeven_entry_rate answers the harder question: what ENTRY fee
    rate (as a fraction of notional) would zero this leg's net PnL?
    If maker already sits below it the leg ships; if the taker rate
    itself is below it the leg was never fee-limited and a maker entry
    is upside, not a rescue.
    """
    n = len(trades)
    exp_taker = (gross - fees_taker) / n
    exp_maker = (gross - fees_maker) / n
    breakeven = (gross / entry_notional) if entry_notional else None
    return {
        "expectancy_taker": exp_taker,
        "expectancy_maker": exp_maker,
        "taker_positive": exp_taker > 0,
        "maker_positive": exp_maker > 0,
        "flipped_to_positive": exp_taker <= 0 < exp_maker,
        "breakeven_entry_rate": breakeven,
        "maker_clears_breakeven": (
            None if breakeven is None else maker <= breakeven
        ),
        # Entry rate the leg needs at this fill probability. The
        # blended rate = taker - fill_p * (taker - maker).
        "blended_entry_rate": taker - fill_probability * (taker - maker),
        "maker_is_rescue": breakeven is not None and (
            taker > breakeven >= taker - fill_probability * (taker - maker)
        ),
    }


def _by_strategy(trades, taker, maker, fill_probability):
    """Per-strategy fee saving, so the lever can be aimed not sprayed."""
    buckets = {}
    for t in trades:
        key = t.get("strategy") or "UNKNOWN"
        b = buckets.setdefault(
            key,
            {"trades": 0, "gross": 0.0, "fees": 0.0, "saving": 0.0},
        )
        b["trades"] += 1
        b["gross"] += float(t.get("gross_pnl") or 0.0)
        b["fees"] += float(t.get("total_fees") or 0.0)
        b["saving"] += (
            float(t["entry"]) * float(t["quantity"]) * (taker - maker)
        )
    out = {}
    for key, b in buckets.items():
        saving = b["saving"] * fill_probability
        fees_maker = b["fees"] - saving
        n = b["trades"]
        out[key] = {
            "trades": n,
            "gross_pnl": b["gross"],
            "net_taker": b["gross"] - b["fees"],
            "net_maker": b["gross"] - fees_maker,
            "saving": saving,
            "expectancy_taker": (b["gross"] - b["fees"]) / n,
            "expectancy_maker": (b["gross"] - fees_maker) / n,
            "fees_saved_pct": 100.0 * saving / b["fees"] if b["fees"] else None,
        }
    return out


def print_report(rec, verbose=True):
    print(f"=== {rec['symbol']} {rec['mode']}  ({rec['trades']} trades)")
    print(f"  source          : {rec['source']}")
    print(
        f"  rates (GST-inc) : taker {rec['taker_rate']:.6f}  "
        f"maker {rec['maker_rate']:.6f}  "
        f"(maker is {100 * (1 - rec['maker_rate'] / rec['taker_rate']):.1f}% cheaper)"
    )
    print(
        f"  ledger recheck  : {rec['ledger_total_fees']:.6f} vs reported "
        f"{rec['reported_total_fees']:.6f} "
        f"(delta {rec['recompute_delta']:+.2e})"
    )
    print(f"  fill probability: {rec['fill_probability']:.2f}")
    print()
    print(f"  gross pnl       : {rec['gross_pnl']:>12.4f}")
    print(f"  fees  taker     : {rec['ledger_total_fees']:>12.4f}")
    print(f"  fees  maker     : {rec['ledger_total_fees'] - rec['saving_at_fill']:>12.4f}")
    print(f"  fee saving      : {rec['saving_at_fill']:>12.4f}"
          f"   (full-fill {rec['saving_full']:.4f})")
    print()
    print(f"  net pnl  taker  : {rec['net_taker']:>12.4f}")
    print(f"  net pnl  maker  : {rec['net_maker']:>12.4f}")
    print(f"  expectancy/trade: {rec['expectancy_taker']:>12.5f} -> "
          f"{rec['expectancy_maker']:>12.5f} "
          f"(+{rec['expectancy_maker'] - rec['expectancy_taker']:.5f})")
    print(f"  fees as % move  : {rec['fee_share_taker']:>12.2f}% -> "
          f"{rec['fee_share_maker']:>12.2f}%")
    v = rec["verdict_changes"]
    print()
    print("  --- verdict gate (net expectancy > 0) ---")
    print(f"    taker: {'PASS' if v['taker_positive'] else 'FAIL'}"
          f"    maker: {'PASS' if v['maker_positive'] else 'FAIL'}"
          f"    flipped: {v['flipped_to_positive']}")
    print(f"    breakeven ENTRY rate : {v['breakeven_entry_rate']:.6f} "
          f"of notional")
    print(f"    blended entry rate  : {v['blended_entry_rate']:.6f} "
          f"(taker {rec['taker_rate']:.6f} -> maker {rec['maker_rate']:.6f})")
    print(f"    maker clears breakeven: {v['maker_clears_breakeven']}"
          f"   maker is a RESCUE (not just upside): {v['maker_is_rescue']}")

    print()
    print("  --- fee-wall geometry (decision/risk/fee_wall.py) ---")
    print(f"    min stop = fees / {FEE_TO_RISK_MAX} of risk")
    print(f"    taker floor {100 * rec['taker_floor']:.3f}% of price  "
          f"-> maker floor {100 * rec['maker_floor']:.3f}%")
    print(f"    trades in the newly-unblocked band : "
          f"{rec['wall_unblockable_trades']}"
          "   (0 = scalp_geometry already clamps to the taker floor,"
          " so the maker floor unlocks nothing here)")
    print(f"    trades below even the maker floor  : "
          f"{rec['still_blocked_trades']}")

    if verbose and rec["by_strategy"]:
        print()
        print("  --- per strategy ---")
        rows = sorted(
            rec["by_strategy"].items(),
            key=lambda kv: kv[1]["saving"],
            reverse=True,
        )
        print(f"    {'strategy':<34}{'n':>5}{'net taker':>11}"
              f"{'net maker':>11}{'saving':>9}{'exp T':>9}{'exp M':>9}")
        for key, s in rows:
            print(
                f"    {key[:34]:<34}{s['trades']:>5}"
                f"{s['net_taker']:>11.4f}{s['net_maker']:>11.4f}"
                f"{s['saving']:>9.4f}{s['expectancy_taker']:>9.4f}"
                f"{s['expectancy_maker']:>9.4f}"
            )


def sweep(symbol, mode, probabilities, path=None):
    """How the saving and the verdict gate move with fill probability."""
    print()
    print(f"=== FILL-PROBABILITY SWEEP: {symbol} {mode}")
    print(f"  {'p':>6}{'saving':>10}{'net pnl':>11}"
          f"{'exp/trade':>11}{'PASS?':>7}")
    for p in probabilities:
        rec = recost(symbol, mode, fill_probability=p, path=path)
        if rec is None:
            return
        v = rec["verdict_changes"]
        print(
            f"  {p:>6.2f}{rec['saving_at_fill']:>10.4f}{rec['net_maker']:>11.4f}"
            f"{rec['expectancy_maker']:>11.5f}"
            f"{'PASS' if v['maker_positive'] else 'FAIL':>7}"
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default=None)
    parser.add_argument("--mode", default="SCALP")
    parser.add_argument(
        "--fill-probability",
        type=float,
        default=1.0,
        help="share of entries that actually rest and fill (default 1.0)",
    )
    parser.add_argument(
        "--sweep",
        action="store_true",
        help="print the fill-probability sweep instead of a single cost",
    )
    parser.add_argument("--json", action="store_true", help="machine output")
    args = parser.parse_args(argv)

    legs = (
        ((args.symbol, args.mode),)
        if args.symbol
        else DEFAULT_LEGS
    )
    probabilities = (
        (0.0, 0.25, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
        if args.sweep
        else (args.fill_probability,)
    )

    records = []
    for symbol, mode in legs:
        rec = recost(symbol, mode, fill_probability=args.fill_probability)
        if rec is None:
            print(f"(skipping {symbol} {mode}: no usable export ledger)")
            continue
        records.append(rec)
        if args.json:
            continue
        if args.sweep:
            sweep(symbol, mode, probabilities)
        else:
            print_report(rec)

    if args.json:
        print(json.dumps(records, indent=2, sort_keys=True))
    elif not records:
        return 1

    if not args.json and not args.sweep:
        print()
        print("=== CROSS-LEG TOTALS (full fill unless --fill-probability given)")
        gross = sum(r["gross_pnl"] for r in records)
        net_t = sum(r["net_taker"] for r in records)
        net_m = sum(r["net_maker"] for r in records)
        print(f"  gross {gross:.4f}   net taker {net_t:.4f}   "
              f"net maker {net_m:.4f}   saving {net_m - net_t:.4f}")
        print(f"  GST-inclusive rates are already applied "
              f"(x{FEE_GST_MULTIPLIER}); specs verified for "
              f"{', '.join(sorted(get_spec(r['symbol']).symbol for r in records))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
