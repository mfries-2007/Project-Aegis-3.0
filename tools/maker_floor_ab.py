"""
Measure which trades the maker-aware fee floor admits.

    python -X utf8 -m tools.maker_floor_ab --symbols BTCUSD,ETHUSD --bars 1500
    python -X utf8 -m tools.maker_floor_ab --probabilities 0,0.5,0.7,1.0

WHAT THIS IS
------------
The maker-aware wall lowers the stop floor from 0.472% of price to
0.330% for a candidate that would rest. That is a claim about which
trades EXIST, so it gets measured rather than asserted.

WHY THE FIRST VERSION OF THIS TOOL WAS WORTHLESS
-----------------------------------------------
It built its own candidates as ``2.2 x ATR`` and then compared each one
to the floor. Two things make that measure nothing:

1. A ``k x ATR`` stop is nearly always WIDER than 0.472%, so it lands
   outside the band the maker floor moves and every probability looks
   identical. It was measuring stops that were never in contention.

2. Worse, it asked ``clears_fee_wall`` about the SAME fill probability
   that set the floor. The floor was derived from ``p``, and then the
   test re-derived the fee share from ``p``, so the comparison was
   ``(p/0.25)/p <= 0.25`` -- true by construction. "Admitted" was
   therefore equal to "total" at every p, which is exactly what the
   output showed.

The fix is to stop inventing candidates. ``tools.maker_candidate_replay``
drives the real strategy roster over the real candle archive and
returns the geometry the strategies actually emitted, and this tool
applies the real seam from decision/decision_engine.py to that
population.

WHY THE BAND IS POPULATED AT ALL
--------------------------------
The strategies' own floor is MIN_STOP_FRACTION = 0.0025 -- BELOW even
the true maker-entry floor of 0.3304%. So strategies do emit candidates
inside the band, and decision_engine.py:536 is genuinely the binding
gate. This is the opposite of the archive-wide figure (662/662 recorded
trades at or above the taker floor, minimum 0.4743%): those are trades
that already got THROUGH, so of course they cleared. Reading a
post-gate population to predict what a pre-gate floor change admits is
the same circularity in a different place.

WHAT IS REPORTED, AND WHAT IT DOES NOT CLAIM
-------------------------------------------
Per fill probability p, on real candidates:

    honored          how many keep their strategy's own geometry instead
                     of falling back to the mode default
    extra vs p=0     the trades the maker floor is responsible for
    required fill p  the fill rate every extra trade DEMANDS

THE COLUMN THAT LOOKS LIKE A MEASUREMENT AND IS NOT
---------------------------------------------------
An earlier draft reported "extra trades that still clear the wall if
the rest was crossed and taken at taker", and it always printed zero.
That is not a finding, it is the definition of the floor: a trade
admitted below 0.472% is narrower than the taker round trip can pay
for, so ``clears_fee_wall(..., entry_leg="taker")`` is False for every
one of them, forever. Asking it and printing the answer dresses up the
wall's own inequality as evidence.

The number that is NOT tautological is the rate the geometry demands:
``required_fill_probability`` inverts the floor and asks how many rests
have to fill before each extra trade pays for itself. At p=0.70 the
floor admits trades that each need at least 69.99% of their rests to
fill as maker. Whether that happens is a question about the tape, not
about arithmetic -- which is why the answer to it is a demo trial
accruing 30 filled rests per strategy (decision/maker_trial.py) and not
another column in this table.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decision.risk.fee_wall import (  # noqa: E402
    ENTRY_REST,
    FEE_TO_RISK_MAX,
    fee_share_of_risk,
    min_stop_fraction,
    required_fill_probability,
)
from tools.maker_candidate_replay import band_histogram, replay  # noqa: E402

DEFAULT_PROBABILITIES = (0.0, 0.5, 0.7, 1.0)
MAKER_ENTRY_PROBABILITY = "AEGIS_MAKER_FILL_PROBABILITY"

# decision/decision_engine.py:530 -- the TP-distance floor applied to
# strategy geometry. Copied here so this tool stays a measurement of the
# SEAM and does not drift from it silently; if the engine changes, the
# import-free constant below is the thing to notice.
TP_DISTANCE_FLOOR = 0.0045


def _wall_kwargs(p):
    """The kwargs decision_engine passes for a resting candidate."""
    return {"entry_leg": ENTRY_REST, "maker_fill_probability": p} if p > 0 else {}


def honors_structural(candidate, symbol, p):
    """
    The engine's seam, decision_engine.py:520-540, as a predicate.

    A candidate keeps its own geometry only when the wall clears it AND
    the target distance clears its floor. The wall is asked with the
    floor's own p -- which is correct here and was the bug in the
    previous version. There it was circular because the floor had been
    applied to the candidate first; here the candidate's distance is
    whatever the STRATEGY emitted, untouched by the floor, so the wall
    is genuinely being asked whether that geometry survives.

    The share_columns below then price the same geometry under the
    other fill assumptions.
    """
    stop_distance = abs(candidate["price"] - candidate["structural_sl"])
    if stop_distance <= 0:
        return False
    share = fee_share_of_risk(
        candidate["price"], stop_distance, symbol=symbol, **_wall_kwargs(p)
    )
    if share is None:
        return False
    return share <= FEE_TO_RISK_MAX and candidate["tp_frac"] >= TP_DISTANCE_FLOOR


def share_columns(candidate, symbol):
    """
    The same geometry priced under each fill assumption, plus the rate
    it demands.

    ``share_maker`` / ``share_taker`` bracket what the trade can pay;
    ``required_fill_p`` is the solve for the rate at which the blended
    schedule exactly meets FEE_TO_RISK_MAX. ``None`` there means no fill
    rate rescues the geometry -- the stop is narrower than even a
    guaranteed maker entry can carry.

    THE MAKER COLUMN IS PRICED AT p = 1.0, AND THAT IS THE POINT
    -----------------------------------------------------------
    `fee_share_of_risk` defaults `maker_fill_probability` to 0.0,
    which is correct for its other callers and wrong for this one. At
    p = 0 a maker rest NEVER fills, so the entry leg is charged at the
    taker rate and `share_maker` comes back EXACTLY equal to
    `share_taker`: the bracket collapses, the tool reports that maker
    and taker cost the same thing, and `required_fill_p` is solved
    against a "maker" column that was never a maker column.

    That is the fee-leg trap this tool exists to measure, and it was
    reproducing it. A bracket has to be the two ENDS of the fill-rate
    range -- guaranteed fill and no fill -- or it is not a bracket.
    """
    stop_distance = abs(candidate["price"] - candidate["structural_sl"])
    if stop_distance <= 0:
        return {}
    return {
        "share_maker": fee_share_of_risk(
            candidate["price"], stop_distance, symbol=symbol,
            entry_leg="maker", maker_fill_probability=1.0),
        "share_taker": fee_share_of_risk(
            candidate["price"], stop_distance, symbol=symbol,
            entry_leg="taker"),
        "required_fill_p": required_fill_probability(
            candidate["price"], stop_distance, symbol=symbol),
    }


def measure(symbol="BTCUSD", probabilities=DEFAULT_PROBABILITIES,
            bars=1500, stride=3, trade_mode="SWING"):
    """
    Admitted candidates per fill probability, on one symbol/mode slice.

    ``survive_*`` are computed over the EXTRA set -- candidates the
    taker baseline refuses and this p honors -- because a candidate the
    taker floor already admitted says nothing about whether the maker
    floor is safe. Only the delta is evidence.
    """
    result = replay(
        symbol=symbol, timeframe="5m", bars=bars, stride=stride,
        trade_mode=trade_mode,
    )
    candidates = result["candidates"]
    if not candidates:
        return None

    rows = []
    for p in probabilities:
        floor = (
            min_stop_fraction(symbol, entry_leg=ENTRY_REST,
                              maker_fill_probability=p)
            if p > 0 else min_stop_fraction(symbol)
        )
        honored, unsavable = [], 0
        required = []
        for candidate in candidates:
            if not honors_structural(candidate, symbol, p):
                continue
            shares = share_columns(candidate, symbol)
            needed = shares.get("required_fill_p")
            if needed is None:
                unsavable += 1
            else:
                required.append(needed)
            honored.append({
                "time": candidate["time"],
                "strategy": candidate["strategy"],
                "side": candidate["side"],
                "price": candidate["price"],
                "stop_frac": candidate["stop_frac"],
                "tp_frac": candidate["tp_frac"],
                **shares,
            })
        rows.append({
            "p": p,
            "floor": floor,
            "floor_pct": 100 * floor,
            "honored": len(honored),
            # Geometry so tight that NO fill rate pays for it. These are
            # the trades that would invert the wall rather than relax it.
            "unsavable": unsavable,
            "required_fill_p_max": max(required) if required else None,
            "required_fill_p_median": (
                sorted(required)[len(required) // 2] if required else None
            ),
            "rows": honored,
        })

    baseline = rows[0]
    for row in rows:
        row["extra_vs_taker_floor"] = row["honored"] - baseline["honored"]
        row["extra_unsavable"] = row["unsavable"] - baseline["unsavable"]

    return {
        "symbol": symbol.upper(),
        "trade_mode": trade_mode,
        "bars_evaluated": result["bars_evaluated"],
        "candidates": len(candidates),
        "bands": band_histogram(candidates),
        "rows": rows,
    }


def render(block):
    """Human-readable block for one symbol/mode slice."""
    lines = [
        f"{block['symbol']} {block['trade_mode']}  "
        f"({block['bars_evaluated']} bars, {block['candidates']} candidates)",
        "  stop-fraction bands (which floor owns this geometry):",
    ]
    for low, high, count in block["bands"]:
        lines.append(f"    [{low * 100:.4f}%, {high * 100:.4f}%) -> {count}")
    lines.append(
        "    p     floor%    honored  +extra  unsavable  need_fill_p")
    for row in block["rows"]:
        need = row["required_fill_p_max"]
        need_text = "     -" if need is None else f"{need * 100:>7.2f}%"
        lines.append(
            f"    {row['p']:.2f}  {row['floor_pct']:.4f}%  "
            f"{row['honored']:>7}  {row['extra_vs_taker_floor']:>+6}  "
            f"{row['extra_unsavable']:>+9}  {need_text}"
        )
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Measure trades admitted by the maker-aware fee floor.")
    parser.add_argument("--symbols", default="BTCUSD")
    parser.add_argument("--modes", default="SWING")
    parser.add_argument("--bars", type=int, default=1500)
    parser.add_argument("--stride", type=int, default=3)
    parser.add_argument(
        "--probabilities", default=",".join(str(p) for p in DEFAULT_PROBABILITIES))
    parser.add_argument("--json", action="store_true",
                        help="dump the full per-candidate detail")
    args = parser.parse_args(argv)

    probabilities = tuple(
        float(p) for p in str(args.probabilities).split(",") if str(p).strip()
    )
    if not probabilities or 0.0 not in probabilities:
        probabilities = (0.0,) + probabilities

    blocks = []
    for symbol in str(args.symbols).split(","):
        for mode in str(args.modes).split(","):
            block = measure(
                symbol=symbol.strip(), probabilities=probabilities,
                bars=args.bars, stride=args.stride, trade_mode=mode.strip(),
            )
            if block:
                blocks.append(block)

    if not blocks:
        emit = sys.stderr if args.json else sys.stdout
        print("No candidates on any requested slice. Nothing to measure.",
              file=emit)
        # Still emit a valid, empty JSON document so a caller parsing
        # stdout never has to special-case "no data".
        if args.json:
            json.dump([], sys.stdout, indent=2)
            print()
        return 0

    for block in blocks:
        # In --json mode the human report goes to stderr, not stdout.
        # Printing both to stdout produced a stream whose first '[' was
        # a band line like "[0.1888%, 0.3304%) -> 12", so the output was
        # unparseable and `--json ... > file` silently wrote garbage.
        # stdout is now JSON and only JSON, which is the point of the
        # flag; stderr keeps the summary visible to whoever ran it.
        emit = sys.stderr if args.json else sys.stdout
        print(render(block), file=emit)
        print(file=emit)

    if args.json:
        json.dump(blocks, sys.stdout, indent=2, default=str)
        print()
        sys.stdout.flush()

    # The cross-slice verdict.
    hi = blocks[0]["rows"][-1]
    p_hi = hi["p"]
    total_extra = sum(b["rows"][-1]["extra_vs_taker_floor"] for b in blocks)
    total_unsavable = sum(b["rows"][-1]["extra_unsavable"] for b in blocks)
    needs = [
        r["required_fill_p"]
        for b in blocks
        for r in b["rows"][-1]["rows"]
        if r.get("required_fill_p") is not None
    ]
    worst = max(needs) if needs else None

    emit = sys.stderr if args.json else sys.stdout
    print(f"VERDICT at p={p_hi:.2f} across {len(blocks)} slices:", file=emit)
    print(f"  extra trades the maker floor admits     : {total_extra:+d}",
          file=emit)
    print(f"  of those, unpayable at ANY fill rate     : {total_unsavable:+d}",
          file=emit)
    if worst is not None:
        print(
            f"  worst fill rate any extra trade demands : {worst * 100:.2f}%",
            file=emit,
        )
    if total_extra <= 0:
        print("  -> admits nothing. The lever is inert on this archive.",
              file=emit)
    elif total_unsavable > 0:
        print("  -> admits geometry that inverts the wall. Keep the lever off.",
              file=emit)
    else:
        print(
            "  -> every extra trade is payable, but ONLY at the fill rate "
            "above.", file=emit,
        )
        print("     That rate is a property of the tape, not of arithmetic:",
              file=emit)
        print("     measure it (30 filled rests per strategy) before enabling.",
              file=emit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
