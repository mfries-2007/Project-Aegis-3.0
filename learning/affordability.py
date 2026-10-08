"""Can this account open a position at all? (2026-10-04)

WHY THIS EXISTS
---------------
``risk.calculate_position_size`` refuses a position when the risk
budget cannot fund ONE lot at the stop distance. On a small account
that refusal is not an exception -- it is the normal outcome, and it
is silent until an order fails. Worse, "cannot trade BTC" and "BTC has
no edge" look identical from the outside: both produce no trades.

So the refusal is computed UP FRONT, per symbol, and reported. It
answers three questions the sizing error never does:

  * which symbols can this balance open at all?
  * what balance WOULD each symbol need?
  * where is that balance on the ladder, i.e. what is the next
    milestone worth trading toward?

THE LADDER IS THE USEFUL PART
-----------------------------
Each rung is the balance at which one more symbol becomes fundable at
the CURRENT stop floor. Since the floor moves with the measured fee
tier (config.instruments.fee_discount -> min_stop_fraction), the
ladder is recomputed rather than hardcoded: a measured discount widens
the tradable set and moves the rungs down, which is exactly the
mechanism by which measuring fees turns into trading capability.
"""

from __future__ import annotations

# Stop widths to price the ladder at. The floors are named after where
# they come from; the wide ones are the honest options because a wide
# stop is where the fee toll collapses (tools/xrp_leverage_plan.py
# measures 0.25R of toll at the taker floor vs 0.06R at 2%).
LADDER_STOPS = (
    ("maker-entry floor", 0.003304),
    ("taker fee-wall floor", 0.00472),
    ("wide 1.00%", 0.0100),
)


def _stop_floors():
    """The live floors from config, falling back to the ladder's own."""
    floors = {}
    try:
        from decision.risk.fee_wall import min_stop_fraction

        floors["taker fee-wall floor"] = float(min_stop_fraction())
    except Exception:  # noqa: BLE001 - a display path must not fail
        floors["taker fee-wall floor"] = 0.00472
    for label, value in LADDER_STOPS:
        floors.setdefault(label, value)
    return floors


def _last_close(symbol):
    try:
        from market_data.candle_service import CandleService

        candles = CandleService().load(symbol=symbol, resolution="1m")
    except Exception:  # noqa: BLE001
        return None
    if not candles:
        return None
    for candle in reversed(candles):
        value = candle.get("close")
        if value:
            return float(value)
    return None


def symbol_requirements(symbols, price=None):
    """Per symbol: 1-lot notional and the balance needed for 1 lot.

    ``min_balance`` is the balance at which the 2% risk cap can fund a
    single lot at that stop: balance >= lot_distance / risk_pct.
    """
    from config.instruments import get_spec

    floors = _stop_floors()
    out = []
    for symbol in symbols:
        spec = get_spec(symbol)
        if spec is None:
            out.append({"symbol": symbol, "error": "no instrument spec"})
            continue
        lot = float(spec.lot_size)
        px = price if price else _last_close(symbol)
        if not px or lot <= 0:
            out.append(
                {"symbol": symbol, "error": "no local price", "lot_size": lot}
            )
            continue
        row = {
            "symbol": symbol,
            "lot_size": lot,
            "price": round(float(px), 6),
            "one_lot_notional": round(lot * float(px), 2),
            "ladder": {},
        }
        for label, stop in floors.items():
            # One lot's stop distance in USD, and the balance that
            # makes the 2% budget cover it.
            distance = lot * float(px) * stop
            row["ladder"][label] = {
                "stop_fraction": stop,
                "one_lot_risk_usd": round(distance, 4),
                "min_balance_for_one_lot": round(distance / 0.02, 2),
                "fee_to_risk_R": None,
            }
        out.append(row)
    return out


def affordability(symbols, balance=2.0, risk_pct=0.02):
    """Which symbols this balance can open, and the next milestone."""
    from config.instruments import fee_rate

    rows = symbol_requirements(symbols)
    for row in rows:
        if row.get("error"):
            continue
        for label, entry in row["ladder"].items():
            stop = entry["stop_fraction"]
            try:
                rate = fee_rate(row["symbol"], "taker") * 2.0
            except Exception:  # noqa: BLE001
                rate = None
            entry["fee_to_risk_R"] = round(rate / stop, 3) if rate else None
            entry["affordable"] = entry["min_balance_for_one_lot"] <= balance

    fundable = [
        r["symbol"]
        for r in rows
        if not r.get("error")
        and any(e["affordable"] for e in r["ladder"].values())
    ]
    blocked = [r["symbol"] for r in rows if r["symbol"] not in fundable]

    # The ladder: for each stop width, the cheapest NOT-YET-affordable
    # symbol, i.e. the next milestone strictly ABOVE this balance.
    #
    # Taking the cheapest across ALL symbols and then skipping it when
    # it is already fundable is wrong: XRP is fundable at $0.35, so
    # that version reported "every symbol is already fundable" at $2
    # and showed no milestones at all -- hiding the BTCUSD rung that
    # is the actual next thing worth trading toward.
    rungs = []
    for label in {lab for r in rows for lab in (r.get("ladder") or {})}:
        pending = [
            (r["ladder"][label]["min_balance_for_one_lot"], r["symbol"])
            for r in rows
            if r.get("ladder", {}).get(label)
            and not r["ladder"][label]["affordable"]
        ]
        if not pending:
            continue
        cheapest = min(needed for needed, _sym in pending)
        rungs.append(
            {
                "stop_label": label,
                "balance_needed": cheapest,
                "unlocks": sorted(
                    sym for needed, sym in pending if needed == cheapest
                ),
            }
        )
    rungs.sort(key=lambda r: r["balance_needed"])

    return {
        "balance": balance,
        "risk_pct": risk_pct,
        "rows": rows,
        "fundable": fundable,
        "blocked": blocked,
        "ladder": rungs,
    }


def verdict(result):
    """One honest line about the account, not a shrug."""
    balance = result["balance"]
    if not result["fundable"]:
        return (
            f"No roster symbol is fundable at ${balance:,.2f}. "
            f"Next milestone: ${result['ladder'][0]['balance_needed']:,.2f} "
            f"for {', '.join(result['ladder'][0]['unlocks'])}."
            if result["ladder"]
            else f"No roster symbol is fundable at ${balance:,.2f}."
        )
    return (
        f"Fundable at ${balance:,.2f}: {', '.join(result['fundable'])}. "
        f"Blocked: {', '.join(result['blocked']) or 'none'}."
    )
