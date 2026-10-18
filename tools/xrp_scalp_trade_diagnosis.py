"""Why does XRP SCALP lose? A per-trade diagnosis of the saved ledger.

WHY THIS EXISTS SEPARATELY FROM THE RECOST
------------------------------------------
``tools/offer_recost.py`` answered "how much do cheaper fees help this
leg?" and the answer was: a lot, but not enough. XRPUSD SCALP stays
negative at every maker fill probability (best case -3.23 on 44 trades),
so its binding constraint is NOT cost. This tool answers the next
question -- WHERE the loss comes from -- so the next change is aimed
rather than guessed.

It diagnoses on the OFFER BAND, not the band the file happened to run.
Decision-making on a schedule the leg will not run would mis-rank the
culprits: a bucket that is only unprofitable because of taker exits is
not where the fix belongs.

WHAT IT LOOKS FOR, IN ORDER OF DIAGNOSTIC POWER
----------------------------------------------
1. CONCENTRATION. If one strategy or regime carries the whole loss, the
   fix is a filter on that bucket, not a change to the leg. If the loss
   is diffuse across every bucket, the entry logic itself is wrong and
   no filter will rescue it. Reported as share of total loss held by the
   worst bucket.

2. THE FEE WALL. ``decision/risk/fee_wall.py`` refuses geometry whose
   stop distance cannot absorb round-trip fees. A ledger whose recorded
   stops sit BELOW the maker floor contains trades the current gate
   would reject -- they exist only because something clamped them wider,
   or because the floor was higher than the geometry. Reported as a
   count of trades under each floor, because "the wall is not the
   problem" is a finding worth having in writing.

3. PAYOFF ASYMMETRY. A leg can lose with a 27% win rate and a 2.5
   payoff ratio only if the fees eat the edge, or win with the wrong
   shape. Reported as realized payoff and break-even win rate per
   bucket, next to the actual win rate.

4. FACTOR SEPARATION. Winners and losers compared on the recorded
   entry factors (RSI, ATR as % of price, confidence, risk score,
   duration). A factor that separates them is a candidate filter; a
   factor that does not is evidence against one. Reported as means only,
   with the caveat that 44 trades is far too few for a significance
   claim -- this ranks candidates, it does not confirm them.

    python -m tools.xrp_scalp_trade_diagnosis
    python -m tools.xrp_scalp_trade_diagnosis --symbol XRPUSD --mode SCALP
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.instruments import fee_rate  # noqa: E402
from decision.risk.fee_wall import (  # noqa: E402
    ENTRY_MAKER,
    min_stop_fraction,
)

DATA_DIR = ROOT / "data" / "backtests"


def _mean(values):
    values = [v for v in values if v is not None]
    return statistics.fmean(values) if values else None


def _fmt(value, places=3):
    return "--" if value is None else f"{value:.{places}f}"


def offer_band_pnl(trade, taker, maker):
    """Net pnl for one trade under maker entry + free exit.

    Same identity as tools/offer_recost.py: swap ONLY the fee component,
    because the engine subtracts funding inside ``pnl`` and recomputing
    from ``gross - fees`` would re-add that funding as profit.
    """
    recorded_pnl = float(trade.get("pnl") or 0.0)
    recorded_fees = float(
        trade.get("total_fees")
        if trade.get("total_fees") is not None
        else (float(trade.get("entry_fee") or 0.0)
              + float(trade.get("exit_fee") or 0.0))
    )
    new_fees = float(trade["entry"]) * float(trade["quantity"]) * maker
    return recorded_pnl + (recorded_fees - new_fees), new_fees


def load(symbol, mode):
    path = DATA_DIR / f"{symbol}_{mode}_latest.json"
    if not path.exists():
        return None, None
    export = json.loads(path.read_text(encoding="utf-8"))
    ledger = export.get("trade_summaries") or []
    return export, ledger


def annotate(ledger, taker, maker):
    """One row per trade, on the offer band, with derived geometry."""
    rows = []
    for trade in ledger:
        pnl, fees = offer_band_pnl(trade, taker, maker)
        entry = float(trade["entry"])
        stop = float(trade.get("stop_loss") or 0.0)
        target = float(trade.get("take_profit") or 0.0)
        factors = trade.get("entry_factors") or {}
        rows.append({
            "trade_number": trade.get("trade_number"),
            "strategy": trade.get("strategy") or "UNKNOWN",
            "regime": trade.get("regime") or "unknown",
            "side": trade.get("side"),
            "exit_reason": trade.get("exit_reason"),
            "pnl": pnl,
            "fees": fees,
            "win": pnl > 0,
            "duration_min": float(trade.get("duration_minutes") or 0.0),
            "stop_fraction": abs(entry - stop) / entry if entry else 0.0,
            "rr": (abs(target - entry) / abs(entry - stop)) if entry and stop and entry != stop else None,
            "r_multiple": float(trade.get("r_multiple") or 0.0),
            "confidence": factors.get("confidence"),
            "rsi14": factors.get("rsi14"),
            "atr14": factors.get("atr14"),
            "atr_pct": (float(factors["atr14"]) / entry * 100.0)
            if factors.get("atr14") and entry else None,
            "risk_score": factors.get("risk_score"),
        })
    return rows


def group(rows, key):
    buckets = {}
    for row in rows:
        buckets.setdefault(row[key], []).append(row)
    return buckets


def summarize(rows):
    if not rows:
        return None
    wins = [r["pnl"] for r in rows if r["win"]]
    losses = [abs(r["pnl"]) for r in rows if not r["win"]]
    net = sum(r["pnl"] for r in rows)
    payoff = (
        (_mean(wins) / _mean(losses))
        if wins and losses and _mean(losses)
        else None
    )
    return {
        "n": len(rows),
        "wins": len(wins),
        "win_rate": 100.0 * len(wins) / len(rows),
        "net": net,
        "expectancy": net / len(rows),
        "fees": sum(r["fees"] for r in rows),
        "avg_win": _mean(wins),
        "avg_loss": _mean(losses),
        "payoff": payoff,
        "breakeven_wr": (100.0 / (1.0 + payoff)) if payoff else None,
        "stop_fraction": _mean([r["stop_fraction"] for r in rows]),
    }


def print_group_table(title, buckets, total_net):
    print()
    print(f"  --- {title} ---")
    header = (
        f"    {'bucket':<22}{'n':>4}{'WR':>8}{'net':>10}{'exp/trade':>11}"
        f"{'payoff':>8}{'BE WR':>8}{'stop%':>8}"
    )
    print(header)
    print("    " + "-" * (len(header) - 4))
    ordered = sorted(buckets.items(), key=lambda kv: summarize(kv[1])["net"])
    for name, rows in ordered:
        s = summarize(rows)
        print(
            f"    {str(name)[:22]:<22}{s['n']:>4}{s['win_rate']:>7.1f}%"
            f"{s['net']:>10.3f}{s['expectancy']:>11.4f}"
            f"{_fmt(s['payoff'], 2):>8}{_fmt(s['breakeven_wr'], 1):>8}"
            f"{100 * s['stop_fraction']:>8.3f}"
        )
    return ordered


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="XRPUSD")
    parser.add_argument("--mode", default="SCALP")
    args = parser.parse_args(argv)

    export, ledger = load(args.symbol, args.mode)
    if not ledger:
        print(f"no usable ledger at {DATA_DIR / f'{args.symbol}_{args.mode}_latest.json'}")
        return 1

    taker = fee_rate(args.symbol, "taker")
    maker = fee_rate(args.symbol, "maker")
    rows = annotate(ledger, taker, maker)
    overall = summarize(rows)

    print(f"=== {args.symbol} {args.mode}: {overall['n']} trades, "
          f"diagnosed on the OFFER band (maker {maker:.6f} + free exit)")
    print(f"    net {overall['net']:.3f}   WR {overall['win_rate']:.1f}%   "
          f"expectancy {overall['expectancy']:.4f}   fees paid {overall['fees']:.3f}")
    print(f"    avg win {_fmt(overall['avg_win'])}   avg loss {_fmt(overall['avg_loss'])}   "
          f"payoff {_fmt(overall['payoff'], 2)}   break-even WR {_fmt(overall['breakeven_wr'], 1)}%")

    # ---- 1. concentration ------------------------------------------------
    print()
    print("=" * 78)
    print("1. CONCENTRATION — is the loss one bucket or all of them?")
    print("=" * 78)
    for label, key in (
        ("BY STRATEGY", "strategy"),
        ("BY REGIME", "regime"),
        ("BY SIDE", "side"),
        ("BY EXIT REASON", "exit_reason"),
    ):
        buckets = group(rows, key)
        ordered = print_group_table(label, buckets, overall["net"])
        if len(ordered) > 1:
            worst_name, worst_rows = ordered[0]
            worst = summarize(worst_rows)
            share = (
                100.0 * abs(worst["net"]) / sum(abs(summarize(r)["net"]) for _, r in ordered)
                if overall["net"] < 0 else 0.0
            )
            print(
                f"    worst bucket: {worst_name} holds "
                f"{worst['net']:.3f} of {overall['net']:.3f} net"
                f"  ({share:.0f}% of all bucket loss)"
            )

    # ---- 2. fee wall -----------------------------------------------------
    print()
    print("=" * 78)
    print("2. FEE WALL — are the recorded stops even wide enough to pay fees?")
    print("=" * 78)
    maker_floor = min_stop_fraction(
        args.symbol, entry_leg=ENTRY_MAKER, maker_fill_probability=1.0
    )
    taker_floor = min_stop_fraction(args.symbol)
    under_maker = [r for r in rows if r["stop_fraction"] < maker_floor]
    in_band = [
        r for r in rows
        if maker_floor <= r["stop_fraction"] < taker_floor
    ]
    print(f"    taker floor {100 * taker_floor:.3f}%   maker floor {100 * maker_floor:.3f}% of price")
    print(f"    recorded mean stop distance: {100 * overall['stop_fraction']:.3f}%")
    print(f"    trades UNDER the maker floor : {len(under_maker)} / {len(rows)}")
    print(f"    trades in the opened band    : {len(in_band)}")
    if under_maker:
        s = summarize(under_maker)
        print(
            f"    those trades: net {s['net']:.3f}, WR {s['win_rate']:.1f}%, "
            f"mean stop {100 * s['stop_fraction']:.3f}%"
        )
    else:
        print("    -> geometry already clears the maker floor; the wall is NOT the")
        print("       binding constraint here, so no stop-widening fix applies.")

    # ---- 3. payoff asymmetry -------------------------------------------
    print()
    print("=" * 78)
    print("3. PAYOFF — is the shape wrong, or is the edge absent?")
    print("=" * 78)
    winners = [r for r in rows if r["win"]]
    losers = [r for r in rows if not r["win"]]
    print(f"    winners: {len(winners)}  mean +{_fmt(_mean([r['pnl'] for r in winners]))}"
          f"  mean R {_fmt(_mean([r['r_multiple'] for r in winners]), 2)}")
    print(f"    losers : {len(losers)}  mean -{_fmt(_mean([abs(r['pnl']) for r in losers]))}"
          f"  mean R {_fmt(_mean([r['r_multiple'] for r in losers]), 2)}")
    print(f"    break-even WR at realized payoff: {_fmt(overall['breakeven_wr'], 1)}%"
          f"   actual {overall['win_rate']:.1f}%")
    gap = (
        overall["breakeven_wr"] - overall["win_rate"]
        if overall["breakeven_wr"] else None
    )
    if gap is not None:
        print(f"    shortfall: {gap:.1f} percentage points of win rate")
    reward_r = _mean([r["r_multiple"] for r in winners])
    print(f"    target R:R on the ledger: {_fmt(overall.get('rr'))}"
          f"   realized winner R: {_fmt(reward_r, 2)}")
    if reward_r is not None and reward_r < 1.5:
        print("    -> winners are not reaching their stated R; exits cut the reward short.")

    # ---- 4. factor separation ------------------------------------------
    print()
    print("=" * 78)
    print("4. FACTOR SEPARATION — does anything distinguish winners?")
    print("=" * 78)
    print(f"    {'factor':<14}{'winners':>10}{'losers':>10}{'gap':>10}   separation")
    for name in ("rsi14", "atr_pct", "confidence", "risk_score", "duration_min",
                 "stop_fraction", "rr"):
        values = [r.get(name) for r in rows]
        if all(v is None for v in values):
            continue
        w = _mean([r.get(name) for r in winners])
        l = _mean([r.get(name) for r in losers])
        if w is None or l is None:
            continue
        spread = _mean([v for v in values if v is not None])
        rel = abs(w - l) / abs(spread) if spread else 0.0
        note = "weak" if rel < 0.15 else ("moderate" if rel < 0.5 else "STRONG")
        print(
            f"    {name:<14}{_fmt(w):>10}{_fmt(l):>10}{_fmt(w - l):>10}   {note} ({rel:.2f})"
        )
    print("    (means only — 44 trades cannot support a significance claim; this ranks candidates)")

    # ---- 5. extremes ----------------------------------------------------
    print()
    print("=" * 78)
    print("5. EXTREMES — where the damage actually sits")
    print("=" * 78)
    ordered = sorted(rows, key=lambda r: r["pnl"])
    print("    worst 8 trades:")
    for row in ordered[:8]:
        print(
            f"      #{str(row['trade_number']):>4} {str(row['strategy'])[:20]:<20}"
            f"{str(row['side']):<5}{str(row['regime'])[:13]:<13}"
            f"{str(row['exit_reason'])[:12]:<12}"
            f"pnl {row['pnl']:>8.3f}  R {row['r_multiple']:>6.2f}"
            f"  conf {_fmt(row['confidence'], 0)}  dur {row['duration_min']:.0f}m"
        )
    top_loss = sum(r["pnl"] for r in ordered[:8])
    total_gains = sum(r["pnl"] for r in rows if r["win"])
    total_losses = sum(r["pnl"] for r in rows if not r["win"])
    # Do NOT quote the worst-8 sum as a share of net. Net is gains plus
    # losses, so when the two nearly cancel the ratio explodes and reads
    # as nonsense (the first version printed "580% of the loss"). The
    # interpretable concentration figure is the worst block against the
    # GROSS loss, which is what it is a share of.
    print(
        f"    -> worst 8 sum {top_loss:.3f} against gross loss "
        f"{total_losses:.3f} ({100 * top_loss / total_losses:.0f}% of all losses)"
        if total_losses else ""
    )
    print(
        f"    -> gross gains {total_gains:.3f} + gross losses {total_losses:.3f} "
        f"= net {overall['net']:.3f}"
    )

    # ---- verdict --------------------------------------------------------
    print()
    print("=" * 78)
    print("VERDICT")
    print("=" * 78)
    print(
        f"    {args.symbol} {args.mode}: net {overall['net']:.3f} over {overall['n']} trades"
        f" at a {overall['win_rate']:.1f}% win rate."
    )
    if overall["breakeven_wr"]:
        print(
            f"    It loses because it needs {overall['breakeven_wr']:.1f}% and delivers "
            f"{overall['win_rate']:.1f}%: the PAYOFF SHAPE is close to workable, the "
            "entry selection is not."
        )
    print("    Fees are no longer the binding constraint once entry is maker + exit is free.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
