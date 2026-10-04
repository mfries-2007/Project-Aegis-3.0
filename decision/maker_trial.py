"""
Maker demo trial: accrue rests, then issue a verdict -- and refuse to
issue one before the evidence exists.

    python -X utf8 -m decision.maker_trial
    python -X utf8 -m tools.maker_trial_status --symbol BTCUSD

WHY A GATE AT ALL
-----------------
Every number a maker trial produces is a ratio, and ratios over tiny
denominators are extremely confident and extremely wrong. One fill out
of one rest is a 100% fill rate, which is why the FIRST draft of the
verdict logic (decision/maker_evidence.summarize, still in place for the
panel) keys on ``placed >= 10``. That threshold is wrong for the purpose
the trial now serves. Placing a rest is cheap and passive -- the system
can pile up thousands of timeouts without ever learning anything about
whether resting entries fill. The quantity that carries information is
the FILLS, because a fill is the only event that produced a trade.

So this module gates on FILLED RESTS, at 30 per strategy, pre-registered
before the data existed. Until a strategy reaches 30 fills, this module
returns ``SUPPRESSED`` for it and no fill-rate or adverse-selection
number is promoted as a verdict. A suppressed verdict is not a failing
verdict, and callers must not treat it as one -- the difference is the
whole point of the gate.

WHY THE VERDICT IS TWO TESTS AND NOT ONE
---------------------------------------
Fill rate alone would promote almost anything. A rest that fills 60% of
the time but only fills when price is one tick from running through it
has a fine fill rate and a terrible one: that is adverse selection, and
it is invisible to the fill rate by construction. tools/maker_floor_ab
shows the arithmetic side -- the extra trades the maker floor admits at
p=0.70 each need at least 61.50% of their rests to fill. So a strategy
is promoted only when it clears BOTH:

  1. fill rate >= 50%  (the pre-registered promote bar), AND
  2. mean adverse selection <= ADVERSE_TOLERANCE_ATR

Failing either one holds the strategy. The hold is not a rejection --
the system still trades these candidates as taker, because
decision/risk/maker_entry.py is dampen-only by contract and this module
must not become a veto.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decision.maker_evidence import (  # noqa: E402
    adverse_selection,
    count_outcomes,
    load_events,
    realized_fee_drag,
    rest_seconds_stats,
    slippage_stats,
)

# -------------------------------------------------
# PRE-REGISTERED GATES
# -------------------------------------------------
# Fixed before the trial ran, so the verdict cannot be tuned to the
# data it judges. Changing any of these after seeing results invalidates
# the trial: the number becomes a description of what was found rather
# than a test of what was predicted.

# Filled rests required per strategy before ANY verdict is issued.
MIN_FILLS_PER_STRATEGY = 30

# Fill rate at or above which a strategy is a promotion candidate.
FILL_RATE_PROMOTE_PCT = 50.0

# A fill rate at or above this is not a success -- it means rests are
# being cancelled and re-placed rather than resting, and it sits above
# the parity band recorded from the maker/maker recost (51-95%).
FILL_RATE_PARITY_MAX_PCT = 95.0

# Mean adverse move, in ATR units, a filled rest may suffer. One ATR of
# adverse movement against the fill is the point where the rest paid for
# a level the market was already leaving.
ADVERSE_TOLERANCE_ATR = 0.25

# -------------------------------------------------
# VERDICT VOCABULARY
# -------------------------------------------------
# SUPPRESSED   fewer than MIN_FILLS_PER_STRATEGY fills. No verdict.
# PROMOTING    both gates cleared at the required fill rate.
# LOW_FILL     filled enough, fill rate below the promote bar.
# ADVERSE      filled enough, fill rate fine, but selection is too costly.
# OVERFILLED   fill rate implausibly high -- rests are not resting.

STATUS_SUPPRESSED = "SUPPRESSED"
STATUS_PROMOTING = "PROMOTING"
STATUS_LOW_FILL = "LOW_FILL"
STATUS_ADVERSE = "ADVERSE"
STATUS_OVERFILLED = "OVERFILLED"


def strategy_key(row):
    """Per-strategy cell key. Sides pooled: the trial's question is
    whether resting works for a strategy, not per direction."""
    return str(row.get("strategy") or "unknown")


def fill_rate_pct(placed, filled):
    """Percent of rests filled, or None when nothing was placed."""
    return 100.0 * filled / placed if placed else None


def verdict_for(filled, rate, adverse_atr,
                min_fills=MIN_FILLS_PER_STRATEGY,
                promote=FILL_RATE_PROMOTE_PCT,
                parity_max=FILL_RATE_PARITY_MAX_PCT,
                tolerance=ADVERSE_TOLERANCE_ATR):
    """
    The gate, as one pure function so it can be tested without events.

    Returns ``(status, reason)``. The suppression check comes FIRST and
    returns immediately: no amount of favourable evidence may produce a
    verdict from an under-filled cell, because a verdict drawn from it
    would be a verdict drawn from noise.
    """
    if filled < min_fills:
        return (
            STATUS_SUPPRESSED,
            f"{filled}/{min_fills} filled rests — no verdict until the "
            f"trial has {min_fills}",
        )
    if rate is None:
        return STATUS_SUPPRESSED, "no rests placed"
    if rate >= parity_max:
        return (
            STATUS_OVERFILLED,
            f"fill rate {rate:.1f}% at/above the {parity_max:.0f}% parity "
            f"ceiling — rests are not resting",
        )
    if rate < promote:
        return (
            STATUS_LOW_FILL,
            f"fill rate {rate:.1f}% below the {promote:.0f}% promote bar",
        )
    if adverse_atr is None:
        return (
            STATUS_ADVERSE,
            f"fill rate {rate:.1f}% clears, but adverse selection is "
            f"UNMEASURED — no candles behind the fills",
        )
    if adverse_atr > tolerance:
        return (
            STATUS_ADVERSE,
            f"fill rate {rate:.1f}% clears, but adverse selection "
            f"{adverse_atr:.3f} ATR exceeds the {tolerance:.2f} ATR "
            f"tolerance",
        )
    return (
        STATUS_PROMOTING,
        f"fill rate {rate:.1f}% >= {promote:.0f}% and adverse selection "
        f"{adverse_atr:.3f} ATR <= {tolerance:.2f} ATR",
    )


def trial_rows(events=None, candles=None,
               min_fills=MIN_FILLS_PER_STRATEGY):
    """
    One row per strategy, gate applied, verdict suppressed until earned.

    ``events`` defaults to the trial's own event file. ``candles`` maps
    SYMBOL -> candle list and is only needed for adverse selection;
    without it the adverse column is None and the verdict says so rather
    than quietly passing on a missing measurement.
    """
    if events is None:
        events = load_events()

    cells = count_outcomes(events, key=strategy_key)
    slip = slippage_stats(events, key=strategy_key)
    rests = rest_seconds_stats(events, key=strategy_key)
    adverse = adverse_selection(events, candles=candles, key=strategy_key)
    drag = realized_fee_drag(events, key=strategy_key)

    rows = []
    for strategy, cell in sorted(cells.items()):
        placed = cell["placed"]
        filled = cell["filled"]
        rate = fill_rate_pct(placed, filled)
        adverse_cell = adverse.get(strategy) or {}
        adverse_mean = adverse_cell.get("mean_adverse_atr")
        status, reason = verdict_for(
            filled, rate, adverse_mean, min_fills=min_fills,
        )
        rows.append({
            "strategy": strategy,
            "placed": placed,
            "filled": filled,
            "timeout": cell["timeout"],
            "crossed": cell["crossed"],
            "fill_rate_pct": round(rate, 1) if rate is not None else None,
            "min_fills": min_fills,
            "fills_remaining": max(min_fills - filled, 0),
            "gate_satisfied": filled >= min_fills,
            "mean_slippage": (slip.get(strategy) or {}).get("mean_slippage"),
            "mean_rest_seconds": (rests.get(strategy) or {}).get(
                "mean_rest_seconds"),
            "mean_adverse_atr": adverse_mean,
            "worst_adverse_atr": adverse_cell.get("worst_adverse_atr"),
            "mean_fee_drag": (drag.get(strategy) or {}).get("mean_drag"),
            "total_fee_drag": (drag.get(strategy) or {}).get("total_drag"),
            "status": status,
            "reason": reason,
        })
    return rows


def accrual(events=None, min_fills=MIN_FILLS_PER_STRATEGY):
    """
    How far the trial is from being able to say anything at all.

    Returns ``(ready, total)`` -- the number of strategies that have
    earned a verdict, and how many are in the pool. Callers that must
    stay silent until the trial matures should gate on ``ready > 0``
    rather than on the absence of an exception.
    """
    rows = trial_rows(events, min_fills=min_fills)
    return (
        sum(1 for row in rows if row["gate_satisfied"]),
        len(rows),
    )


def load_candles(symbols, timeframe="1m", root=None):
    """
    Real candles for adverse selection, keyed by symbol.

    Fail-open: a symbol with no archive is simply absent, and the
    adverse column for its strategies reports unmeasured rather than
    zero. Reporting zero would let an unmeasured strategy pass a gate
    it never ran.
    """
    base = (Path(root) if root else Path("data")) / "candles"
    out = {}
    for symbol in symbols:
        path = base / str(symbol).upper() / f"{timeframe}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            for key in ("candles", "data", "bars"):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
        if isinstance(data, list) and data:
            out[str(symbol).upper()] = data
    return out


def _load_candles_from_events(events, timeframe="1m"):
    symbols = {
        str(row.get("symbol") or "").upper()
        for row in events
        if row.get("symbol")
    }
    return load_candles(sorted(symbols), timeframe=timeframe)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Maker trial accrual state and gated verdict.")
    parser.add_argument("--min-fills", type=int, default=MIN_FILLS_PER_STRATEGY)
    parser.add_argument("--timeframe", default="1m")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    events = load_events()
    candles = _load_candles_from_events(events, args.timeframe)
    rows = trial_rows(events, candles=candles, min_fills=args.min_fills)

    if args.json:
        json.dump(rows, sys.stdout, indent=2, default=str)
        print()
        return 0

    if not rows:
        print("no rests placed yet — the trial has produced no evidence")
        return 0

    ready, total = accrual(events, min_fills=args.min_fills)
    print(
        f"maker trial: {len(events)} events, {ready}/{total} strategies "
        f"past the {args.min_fills}-fill gate"
    )
    print(
        "  strategy        placed filled  need   fill%  adverseATR   status"
    )
    for row in rows:
        adverse = (
            "     n/a" if row["mean_adverse_atr"] is None
            else f"{row['mean_adverse_atr']:>10.3f}"
        )
        print(
            f"  {row['strategy']:<16}"
            f"{row['placed']:>6} {row['filled']:>6}"
            f"{row['fills_remaining']:>6}"
            f"{(row['fill_rate_pct'] if row['fill_rate_pct'] is not None else 0):>7.1f}"
            f"{adverse}   {row['status']}"
        )
    if ready == 0:
        print(
            f"\n  VERDICT SUPPRESSED for every strategy: none has reached "
            f"{args.min_fills} filled rests."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())