"""Re-cost a saved export ledger under BOTH levers at once.

Read-only measurement. ``tools/maker_recost.py`` prices a maker ENTRY
only and deliberately leaves the exit at taker. That is the right
default -- an exit is marketable -- but it is not the schedule the four
XRP/DOGE launchers now wire. Those set ``AEGIS_SCALPER_OFFER=1`` and
``entry_leg=MAKER``, so the leg they model is:

    entry  maker     0.0236% of entry notional
    exit   FREE      0.0000%  (Scalper Offer waives the close)

This tool answers the question maker_recost.py cannot: what does the
COMBINED band look like, and what should a re-run print?

WHY IT RECOMPUTES PER TRADE RATHER THAN SCALING THE TOTAL
---------------------------------------------------------
A fee reduction is not a uniform subtraction. A losing trade whose
gross loss was smaller than the fee it paid becomes a WIN once the fee
falls. So win rate, profit factor and max drawdown all move with the
fee schedule, not just net PnL. Summing the saving and subtracting it
from the headline would report a new net PnL against the OLD win rate
and the OLD drawdown -- a table that describes no run.

WHAT THIS IS AND IS NOT
-----------------------
It is: the exact cash picture for the ledger that already exists, under
a different price list. Fees cancel with size, so this is arithmetic on
recorded prices and quantities, not a backtest guess.

It is NOT a backtest. It cannot model the maker REST not filling (the
sweep below shows what a 0.7 fill probability costs), and it cannot
model the trade set CHANGING because the fee wall's stop floor moved.
That second one matters, so the tool asks the gate for both floors and
reports how many recorded trades sit inside the newly-unblocked band:
if that count is 0 the geometry already respected the taker floor and
the re-cost is a faithful estimate of a re-run. If it is non-zero, the
re-run may open positions this ledger never took, and the numbers here
are a floor, not a forecast.

    python -m tools.offer_recost
    python -m tools.offer_recost --symbol XRPUSD --mode SWING
    python -m tools.offer_recost --fill-probability 0.7
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.instruments import fee_rate  # noqa: E402
from decision.risk.fee_wall import (  # noqa: E402
    ENTRY_MAKER,
    min_stop_fraction,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "backtests"

DEFAULT_LEGS = (
    ("XRPUSD", "SWING"),
    ("XRPUSD", "SCALP"),
    ("DOGEUSD", "SWING"),
    ("DOGEUSD", "SCALP"),
)

# The bands the user is being asked to compare.
TAKER_BOTH = "taker/taker"
MAKER_ONLY = "maker entry, taker exit"
MAKER_OFFER = "maker entry, free exit (offer)"
BANDS = (TAKER_BOTH, MAKER_ONLY, MAKER_OFFER)

# Which schedule each band says it is, for reconstructing a band from
# an export's own cost_model block.
BAND_SCHEDULES = {
    TAKER_BOTH: ("taker", False),
    MAKER_ONLY: ("maker", False),
    MAKER_OFFER: ("maker", True),
}
SCHEDULE_BANDS = {v: k for k, v in BAND_SCHEDULES.items()}

# Money tolerances for the control check. The ledger re-prices from
# rounded prices and quantities, so an exact bit-for-bit match is not
# available; 1 cent on the total, and 5 cents on a per-leg net, is
# tight enough to catch a schedule mismatch (which is whole dollars)
# without flagging rounding.
FEE_TOLERANCE = 5e-3
NET_TOLERANCE = 5e-2

def declared_band(export):
    """The band an export says it was run under, or None.

    This exists because assuming taker/taker as the control is wrong
    for most of the current corpus: three of the four XRP/DOGE legs
    were already maker-entry runs. Re-pricing those at taker/taker
    produces a fee figure the file never reported, and a control that
    cannot match the file it is checking is not a control.

    Returns (band, source) where source is "cost_model" when the
    export declared it, None when the file predates the block.
    """
    block = export.get("cost_model")
    if not block:
        return None, None
    entry_leg = str(block.get("entry_leg") or "").lower()
    exit_free = bool(block.get("scalper_offer"))
    # A "rest" entry is a maker leg for pricing purposes at p=1.0 and a
    # blend below it; the band table only needs the maker/taker axis.
    if entry_leg in ("maker", "rest"):
        return SCHEDULE_BANDS[("maker", exit_free)], "cost_model"
    if entry_leg == "taker":
        return SCHEDULE_BANDS[("taker", exit_free)], "cost_model"
    return None, None


def export_path(symbol, mode):
    return DATA_DIR / f"{symbol}_{mode}_latest.json"


def _max_drawdown(trades):
    """Peak-to-trough on the re-costed per-trade series, in cash."""
    equity = 0.0
    peak = 0.0
    worst = 0.0
    for trade in trades:
        equity += trade["pnl"]
        peak = max(peak, equity)
        worst = max(worst, peak - equity)
    return worst


def _stats(trades):
    """Headline metrics for one re-costed view of the ledger."""
    if not trades:
        return None
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [abs(t["pnl"]) for t in trades if t["pnl"] < 0]
    gross_profit = sum(wins)
    gross_loss = sum(losses)
    net = sum(t["pnl"] for t in trades)
    n = len(trades)
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": 100.0 * len(wins) / n,
        "net_pnl": net,
        "expectancy": net / n,
        "profit_factor": (
            gross_profit / gross_loss
            if gross_loss
            else float("inf") if gross_profit > 0 else 0.0
        ),
        "total_fees": sum(t["fees"] for t in trades),
        "gross_pnl": sum(t["gross"] for t in trades),
        "max_drawdown": _max_drawdown(trades),
        "average_win": statistics.fmean(wins) if wins else 0.0,
        "average_loss": statistics.fmean(losses) if losses else 0.0,
    }


def _breakeven_wr(stats):
    """Win rate at which this payoff ratio stops making money."""
    if not stats or not stats["average_win"] or not stats["average_loss"]:
        return None
    payoff = stats["average_win"] / stats["average_loss"]
    return 100.0 / (1.0 + payoff)


def recost(symbol, mode, fill_probability=1.0, path=None):
    """Re-price one export's ledger under every fee schedule.

    ``fill_probability`` scales how much of the entry leg actually
    rests and fills as maker; the remainder is charged at taker, which
    is the take-if-crossed branch of the same policy the live executor
    runs. 1.0 is the optimistic bound.
    """
    path = path or export_path(symbol, mode)
    if not path.exists():
        return None

    export = json.loads(path.read_text(encoding="utf-8"))
    ledger = export.get("trade_summaries") or []
    if not ledger:
        return None

    taker = fee_rate(symbol, "taker")
    maker = fee_rate(symbol, "maker")
    blended = taker - fill_probability * (taker - maker)

    views = {name: [] for name in BANDS}

    for trade in ledger:
        entry = float(trade["entry"])
        exit_price = float(trade["exit"])
        quantity = float(trade["quantity"])
        gross = float(trade.get("gross_pnl") or 0.0)
        recorded_pnl = float(trade.get("pnl") or 0.0)
        recorded_fees = float(
            trade.get("total_fees")
            if trade.get("total_fees") is not None
            else (float(trade.get("entry_fee") or 0.0)
                  + float(trade.get("exit_fee") or 0.0))
        )
        entry_notional = entry * quantity
        exit_notional = exit_price * quantity

        # THE IDENTITY: swap ONLY the fee component and leave every
        # other recorded component alone. ``gross - fees`` is NOT the
        # recorded pnl, because the engine subtracts funding inside
        # ``pnl`` (a positive rate costs a long and PAYS a short).
        # Recomputing from gross would silently re-add funding as
        # profit and overstate every band below -- the first version of
        # this tool did exactly that and its control could not
        # reproduce the file it claimed to be checking.
        for name in BANDS:
            entry_leg, exit_free = BAND_SCHEDULES[name]
            entry_rate = blended if entry_leg == "maker" else taker
            exit_rate = 0.0 if exit_free else taker
            band_fees = (
                entry_notional * entry_rate
                + exit_notional * exit_rate
            )
            views[name].append({
                "gross": gross,
                "fees": band_fees,
                "pnl": recorded_pnl + (recorded_fees - band_fees),
            })

    summary = export.get("summary") or {}
    declared, declared_source = declared_band(export)
    results = {name: _stats(rows) for name, rows in views.items()}

    # The control has to be the SAVED schedule, not a fixed one. If the
    # file declares no cost_model (it predates the block), pick the band
    # that reproduces its reported fees -- and say it was inferred.
    reported_fees = summary.get("total_fees")
    control, control_source = declared, declared_source
    if control is None and reported_fees is not None:
        closest = min(
            BANDS,
            key=lambda name: abs(
                results[name]["total_fees"] - float(reported_fees)
            ),
        )
        delta = abs(results[closest]["total_fees"] - float(reported_fees))
        if delta <= FEE_TOLERANCE * max(1.0, len(ledger)):
            control = closest
            control_source = "inferred from reported fees"

    reported_net = summary.get("net_pnl")
    control_ok = False
    if control is not None and reported_net is not None:
        control_ok = abs(
            results[control]["net_pnl"] - float(reported_net)
        ) <= NET_TOLERANCE
    fees_match = False
    if control is not None and reported_fees is not None:
        fees_match = abs(
            results[control]["total_fees"] - float(reported_fees)
        ) <= FEE_TOLERANCE * max(1.0, len(ledger))

    return {
        "symbol": symbol,
        "mode": mode,
        "source": str(path),
        "fill_probability": fill_probability,
        "taker_rate": taker,
        "maker_rate": maker,
        "blended_entry_rate": blended,
        "reported_total_fees": reported_fees,
        "reported_net_pnl": reported_net,
        "reported_win_rate": summary.get("win_rate"),
        "control_band": control,
        "control_source": control_source,
        "control_matches": control_ok,
        "control_fees_match": fees_match,
        "results": results,
        "taker_floor": min_stop_fraction(symbol),
        "maker_floor": min_stop_fraction(
            symbol,
            entry_leg=ENTRY_MAKER,
            maker_fill_probability=fill_probability,
        ),
        "trades_in_unblocked_band": _unblocked_band(
            symbol, ledger, fill_probability
        ),
    }


def _unblocked_band(symbol, ledger, fill_probability):
    """Recorded trades whose stop sits in the newly-opened fee-wall band."""
    maker_floor = min_stop_fraction(
        symbol,
        entry_leg=ENTRY_MAKER,
        maker_fill_probability=fill_probability,
    )
    taker_floor = min_stop_fraction(symbol)
    count = 0
    for trade in ledger:
        entry = float(trade["entry"])
        if not entry:
            continue
        fraction = abs(entry - float(trade["stop_loss"])) / entry
        if maker_floor <= fraction < taker_floor:
            count += 1
    return count


def print_report(rec):
    symbol, mode = rec["symbol"], rec["mode"]
    print(f"=== {symbol} {mode}   ({rec['source']})")
    print(
        f"  rates (GST-inc): taker {rec['taker_rate']:.6f}  "
        f"maker {rec['maker_rate']:.6f}  "
        f"blended entry {rec['blended_entry_rate']:.6f} "
        f"at fill p={rec['fill_probability']:.2f}"
    )
    print()

    control_name = rec["control_band"]
    print("  CONTROL — the schedule the file itself declares must reproduce it:")
    if control_name is None:
        print(
            f"    no cost_model block and no band reproduces the reported "
            f"fees ({rec['reported_total_fees']}) -- DO NOT TRUST the rows below"
        )
    else:
        control = rec["results"][control_name]
        print(
            f"    band        {control_name}"
            f"   (source: {rec['control_source']})"
        )
        print(
            f"    ledger fees {control['total_fees']:.6f}  vs reported "
            f"{rec['reported_total_fees']:.6f}"
        )
        print(
            f"    ledger net  {control['net_pnl']:.6f}  vs reported "
            f"{rec['reported_net_pnl']:.6f}"
        )
        print(
            f"    ledger WR   {control['win_rate']:.2f}%  vs reported "
            f"{rec['reported_win_rate']}%"
        )
        print(
            f"    MATCH: {'YES' if rec['control_matches'] else 'NO -- ledger and summary disagree'}"
        )
    print()

    header = (
        f"  {'band':<38}{'trades':>7}{'WR':>8}{'net':>11}"
        f"{'exp/trade':>11}{'PF':>8}{'maxDD':>9}{'fees':>10}"
    )
    print(header)
    print("  " + "-" * (len(header) - 2))
    for name in BANDS:
        s = rec["results"][name]
        marker = " *" if name == control_name else ""
        pf = "inf" if s["profit_factor"] == float("inf") else f"{s['profit_factor']:.3f}"
        print(
            f"  {name + marker:<38}{s['trades']:>7}{s['win_rate']:>7.2f}%"
            f"{s['net_pnl']:>11.4f}{s['expectancy']:>11.5f}"
            f"{pf:>8}{s['max_drawdown']:>9.4f}{s['total_fees']:>10.4f}"
        )
    print("    (* = the band this file actually ran)")

    final = rec["results"][MAKER_OFFER]
    base = (
        rec["results"][control_name]
        if control_name
        else rec["results"][TAKER_BOTH]
    )
    be = _breakeven_wr(final)
    print()
    print("  OFFER BAND vs the band this file actually ran:")
    print(
        f"    net pnl  {base['net_pnl']:>10.4f} -> {final['net_pnl']:>10.4f}  "
        f"({final['net_pnl'] - base['net_pnl']:+.4f})"
    )
    print(
        f"    fees     {base['total_fees']:>10.4f} -> {final['total_fees']:>10.4f}  "
        f"({100.0 * (1 - final['total_fees'] / base['total_fees']) if base['total_fees'] else 0:.1f}% cheaper)"
    )
    print(
        f"    win rate {base['win_rate']:>10.2f}% -> {final['win_rate']:>9.2f}%   "
        f"trades flipped to winners: {final['wins'] - base['wins']}"
    )
    if be is not None:
        print(
            f"    break-even WR at realized payoff b="
            f"{final['average_win'] / final['average_loss']:.2f} is {be:.1f}% — "
            f"actual {final['win_rate']:.1f}% "
            f"({'ABOVE' if final['win_rate'] > be else 'BELOW'}) break-even"
        )
    print(
        f"    verdict gate (net expectancy > 0): "
        f"{'PASS' if final['expectancy'] > 0 else 'FAIL'}"
        f"   (taker was {'PASS' if base['expectancy'] > 0 else 'FAIL'})"
    )
    print()
    print("  fee-wall geometry (can the re-cost understate a re-run?):")
    print(
        f"    taker floor {100 * rec['taker_floor']:.3f}% -> "
        f"maker floor {100 * rec['maker_floor']:.3f}% of price"
    )
    in_band = rec["trades_in_unblocked_band"]
    print(
        f"    recorded trades inside the newly-unblocked band: {in_band}"
    )
    # Be precise about what a zero count does and does not bound. It
    # means no trade ALREADY in this ledger was enabled by the lower
    # floor, so re-pricing the recorded set is faithful. It does NOT
    # mean a re-run takes the same trades: a lower floor can admit NEW
    # candidate signals whose stops were previously too tight, and this
    # tool cannot see those because they never became trades. The
    # re-run is the authority; this is a floor on it.
    if in_band == 0:
        print(
            "    -> no recorded trade was floor-blocked, so re-pricing the "
            "existing set is faithful;\n        a re-run may still ADD floor-"
            "limited candidates this tool cannot see"
        )
    else:
        print(
            "    -> recorded trades live in the newly-opened band; a re-run "
            "will price (and possibly take) more"
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default=None)
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--fill-probability", type=float, default=1.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    legs = (
        ((args.symbol, args.mode),) if args.symbol else DEFAULT_LEGS
    )

    records = []
    for index, (symbol, mode) in enumerate(legs):
        rec = recost(
            symbol, mode, fill_probability=args.fill_probability
        )
        if rec is None:
            print(f"(skipping {symbol} {mode}: no usable ledger)")
            continue
        records.append(rec)
        if args.json:
            continue
        if index:
            print()
        print_report(rec)

    if args.json:
        print(json.dumps(records, indent=2, sort_keys=True))
    elif records:
        print()
        print("=== TOTAL ACROSS LEGS (each leg vs its own saved band)")
        base = sum(
            r["results"][r["control_band"] or TAKER_BOTH]["net_pnl"]
            for r in records
        )
        final = sum(r["results"][MAKER_OFFER]["net_pnl"] for r in records)
        fees = sum(
            r["results"][r["control_band"] or TAKER_BOTH]["total_fees"]
            for r in records
        )
        fees_new = sum(r["results"][MAKER_OFFER]["total_fees"] for r in records)
        print(f"  net pnl {base:.4f} -> {final:.4f}   ({final - base:+.4f})")
        print(f"  fees    {fees:.4f} -> {fees_new:.4f}   ({100.0 * (1 - fees_new / fees):.1f}% cheaper)")
        bad = [r["symbol"] + " " + r["mode"] for r in records if not r["control_matches"]]
        if bad:
            print(f"  WARNING: control did not match for {', '.join(bad)}")
    else:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
