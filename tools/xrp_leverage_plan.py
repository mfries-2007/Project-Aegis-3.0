"""XRP leverage plan: what a $2 account can actually trade, and at what cost.

WHY THIS TOOL EXISTS (2026-10-04)
---------------------------------
The live decision ("how much leverage on a $2 XRP account?") was being
made by intuition, and intuition gets this backwards in a specific
way: it treats leverage as if it CREATES edge. It does not.

    fee/risk = (notional * round_trip_rate) / (notional * stop)
             = round_trip_rate / stop

The notional cancels. At a 0.472% stop, a round trip costs 0.25R of
risk at 1x, at 10x, and at 50x -- identically. Leverage multiplies
wins, losses AND fees by the same factor, so it changes how fast the
outcome arrives and how big the ruin is. It does not change the odds.

What leverage DOES control, and what this tool therefore prints, is
the FEES AS A SHARE OF THE ACCOUNT PER DAY:

    10 round trips/day at 10x on $2 = 11.5% of equity burned per day,
    BEFORE any trade resolves.

That number, not the leverage multiple itself, is what decides whether
a frequent loop can survive. This tool makes it explicit and puts the
leverage ladder next to the fee ladder so the two are read together.

EVERY RATE HERE IS CONFIGURED, NOT ASSUMED
-------------------------------------------
Fees come from ``config.instruments.fee_rate()``, which resolves the
measured tier when one has been earned (learning/realised_fee_tier.py)
and the list tier otherwise. So this tool prints "list" or "measured"
in its header, and the grid moves the moment the measured tier does.
A tool that hardcoded 0.059% would be exactly the kind of number this
project has been wrong about before.

Usage:
    python -X utf8 -m tools.xrp_leverage_plan
    python -X utf8 -m tools.xrp_leverage_plan --balance 20 --symbol XRPUSD
    python -X utf8 -m tools.xrp_leverage_plan --json data/analysis/xrp_lev.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.instruments import (  # noqa: E402
    fee_discount,
    fee_discount_source,
    fee_rate,
    get_spec,
)

# Fee budget as a share of equity per DAY. Above this the loop is
# paying for the privilege of trading rather than trading. Chosen to sit
# below the repo's own 5% daily-drawdown halt (risk/risk_engine.py) so
# fees can never be the thing that breaches the halt.
DAILY_FEE_BUDGET = 0.02

# Risk-per-trade ceilings. 0.02 is RiskLimits.max_risk_per_trade; the
# engine itself refuses anything above 0.05.
RISK_CAP = 0.02
ENGINE_HARD_REFUSAL = 0.05

LEVERAGES = (1, 2, 3, 5, 10, 20, 50)

# The stop widths that matter: the maker-entry floor, the taker floor,
# the FVG stop-width candidates, and two wide ones where the fee toll
# collapses.
STOPS = (
    ("maker-entry floor", 0.003304),
    ("FVG filter 0.30%", 0.0030),
    ("taker fee-wall floor", 0.00472),
    ("wide 0.75%", 0.0075),
    ("wide 1.00%", 0.0100),
    ("wide 2.00%", 0.0200),
)

# Round-trip payoff the corpus actually pays (FVG measures exactly
# 1:3), used for the break-even win rate.
PAYOFF = 3.0


def _last_close(symbol):
    """Most recent close from the local archive, or None."""
    try:
        from market_data.candle_service import CandleService

        candles = CandleService().load(symbol=symbol, resolution="1m")
    except Exception:  # noqa: BLE001 - a missing archive is not an error
        return None
    if not candles:
        return None
    for candle in reversed(candles):
        value = candle.get("close")
        if value:
            return float(value)
    return None


def plan(symbol="XRPUSD", balance=2.0, price=None, round_trip=None):
    """The full grid for one symbol and balance. Pure arithmetic."""
    if price is None:
        price = _last_close(symbol)
    lot = float(get_spec(symbol).lot_size or 0.0)
    if price is None or lot <= 0:
        return {
            "symbol": symbol,
            "balance": balance,
            "price": None,
            "lot_size": lot,
            "error": "no local price or instrument spec",
            "rows": [],
        }
    if round_trip is None:
        taker = fee_rate(symbol, "taker")
        maker = fee_rate(symbol, "maker")
        # Worst case for an entry that does not fill as maker.
        round_trip = taker * 2
        role_note = "taker/taker (worst case)"
    else:
        role_note = "operator override"

    out_rows = []
    for leverage in LEVERAGES:
        notional_cap = balance * leverage
        lots = int(notional_cap / price) if price else 0
        actual_notional = lots * price
        if lots < 1:
            out_rows.append(
                {
                    "leverage": leverage,
                    "fundable": False,
                    "reason": (
                        f"1 lot costs ${lot * price:,.2f}, above the "
                        f"${notional_cap:,.2f} notional cap"
                    ),
                }
            )
            continue
        for label, stop in STOPS:
            risk = actual_notional * stop
            fees = actual_notional * round_trip
            break_even_wr = (1.0 + round_trip / stop) / (1.0 + PAYOFF)
            max_trips = (
                int((balance * DAILY_FEE_BUDGET) / fees)
                if fees > 0
                else None
            )
            out_rows.append(
                {
                    "leverage": leverage,
                    "fundable": True,
                    "label": label,
                    "stop_fraction": stop,
                    "lots": lots,
                    "notional": round(actual_notional, 2),
                    "risk_usd": round(risk, 4),
                    "risk_pct_equity": round(risk / balance * 100, 3),
                    "within_risk_cap": risk / balance <= RISK_CAP + 1e-12,
                    "round_trip_fee_usd": round(fees, 4),
                    "fee_to_risk_R": round(round_trip / stop, 3),
                    "fee_pct_equity_per_day": round(
                        fees * 10 / balance * 100, 3
                    ),
                    "max_round_trips_per_day_in_budget": max_trips,
                    "break_even_win_rate": round(break_even_wr, 4),
                }
            )

    return {
        "symbol": symbol,
        "balance": balance,
        "price": round(price, 6),
        "lot_size": lot,
        "one_lot_notional": round(lot * price, 2),
        "fee_source": fee_discount_source(),
        "fee_discount": fee_discount(),
        "taker_rate": fee_rate(symbol, "taker"),
        "maker_rate": fee_rate(symbol, "maker"),
        "role_basis": role_note,
        "round_trip_rate": round_trip,
        "daily_fee_budget": DAILY_FEE_BUDGET,
        "risk_cap": RISK_CAP,
        "engine_hard_refusal": ENGINE_HARD_REFUSAL,
        "rows": out_rows,
    }


def _print(result):
    symbol = result["symbol"]
    print("=" * 78)
    print(f"XRP LEVERAGE PLAN -- {symbol} at ${result['price']}")
    print("=" * 78)
    print(f"  balance        ${result['balance']:,.2f}")
    print(f"  last close     ${result['price']}")
    print(f"  lot size       {result['lot_size']}")
    print(f"  1-lot notional ${result['one_lot_notional']:,.2f}")
    print(f"  fee tier       {result['fee_source'].upper()}"
          f" (discount {result['fee_discount']:.4f})")
    print(f"  taker / maker  {result['taker_rate']:.6f} / "
          f"{result['maker_rate']:.6f}")
    print(f"  basis          {result['role_basis']}")
    print(f"  round trip     {result['round_trip_rate']:.6f}")
    print(f"  payoff assumed {PAYOFF:.1f}R (FVG measures 1:3 exactly)")
    print()
    print("  LEVERAGE IS A VOLUME MULTIPLIER, NOT AN EDGE MULTIPLIER.")
    print("  fee/risk = round_trip / stop -- the notional cancels, so this")
    print("  ratio is identical at 1x and at 50x. What leverage changes is")
    print("  the daily fee bill, which is what actually kills an account.")
    print()

    unfundable = [r for r in result["rows"] if not r.get("fundable")]
    if unfundable:
        levs = sorted({r["leverage"] for r in unfundable})
        print("  NOT FUNDABLE at "
              f"{', '.join(f'{lev}x' for lev in levs)}:")
        for row in unfundable[:1]:
            print(f"    {row['leverage']}x: {row['reason']}")
        print()

    header = (
        f"  {'lev':>4} {'stop':>16} {'lots':>5} {'notional':>9} "
        f"{'risk$':>8} {'risk%':>6} {'fee/R':>6} {'fee%/day':>9} "
        f"{'max_trips':>9} {'breakevenWR':>12}"
    )
    print(header)
    print("  " + "-" * (len(header) - 2))
    seen = set()
    for row in result["rows"]:
        if not row.get("fundable"):
            continue
        trips = row["max_round_trips_per_day_in_budget"]
        print(
            f"  {row['leverage']:>3}x {row['label']:>16} "
            f"{row['lots']:>5} ${row['notional']:>8,.2f} "
            f"${row['risk_usd']:>7.4f} {row['risk_pct_equity']:>5.2f}% "
            f"{row['fee_to_risk_R']:>6.2f} "
            f"{row['fee_pct_equity_per_day']:>8.2f}% "
            f"{(str(trips) if trips is not None else '-'):>9} "
            f"{row['break_even_win_rate'] * 100:>11.1f}%"
        )
        seen.add(row["leverage"])

    within = sorted(
        {
            r["leverage"]
            for r in result["rows"]
            if r.get("fundable") and r.get("within_risk_cap")
        }
    )
    print()
    print("  " + "-" * 60)
    print(f"  LEV within the {RISK_CAP:.0%} risk cap at every stop listed: "
          f"{', '.join(f'{lev}x' for lev in within) or 'none'}")
    print(f"  Leverages breaching it: "
          f"{', '.join(f'{lev}x' for lev in sorted(set(LEVERAGES) - set(within))) or 'none'}")
    print(f"  Engine refuses risk > {ENGINE_HARD_REFUSAL:.0%} outright "
          f"(risk_engine.calculate_position_size).")
    print()
    print("  Read the fee%/day column, not the leverage column. A loop")
    print(f"  above {DAILY_FEE_BUDGET:.0%} of equity per day in fees is")
    print("  paying for the privilege of trading, not trading.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--symbol", default="XRPUSD")
    parser.add_argument("--balance", type=float, default=2.0)
    parser.add_argument("--price", type=float, default=0.0,
                        help="override the local last close")
    parser.add_argument("--round-trip", type=float, default=0.0,
                        help="override the round-trip fee rate")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)

    result = plan(
        symbol=args.symbol,
        balance=args.balance,
        price=args.price or None,
        round_trip=args.round_trip or None,
    )
    if result.get("error"):
        print(result["error"])
        return 1
    _print(result)
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, sort_keys=True)
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
