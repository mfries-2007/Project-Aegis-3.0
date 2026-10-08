"""
Can a $1 account place a real Delta order? The lot-grid arithmetic.

This exists because the request was "buy a lot of BTC in $1 using
leverage". Whether that is possible is decided by ONE function in this
repo, `config.instruments.round_quantity_to_lots`:

    lots = int(quantity / lot_size)      # FLOORED
    if lots < 1: return 0.0               # NO POSITION EXISTS

So the minimum executable position on a symbol is exactly one lot, and
anything below it rounds to ZERO — not to a fraction, not to a token
amount. Leverage changes the notional you can CONTROL; it does not change
the minimum lot you must BUY.

That gives a hard floor on account size per symbol:

    account_needed = one_lot_notional / leverage

and the number below is measured from the exchange-verified lot sizes in
config/instruments.py against the live prices in the candle archive.

Run:  python -m tools.one_dollar_feasibility
"""

from __future__ import annotations

import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# What the operator asked about.
ACCOUNT_USD = 1.00

# Leverage levels worth showing. Delta's list-tier max leverage is not
# assumed here — these are SCENARIOS, and the actual account limit must be
# read from the exchange before anything is placed.
LEVERAGE_SCENARIOS = (1, 2, 3, 5, 10, 20, 50, 100)


def last_close(symbol):
    path = os.path.join("data", "candles", symbol, "1m.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, list) or not data:
        return None
    for row in reversed(data):
        if row.get("close") is not None:
            return float(row["close"])
    return None


def main():
    from config.instruments import INSTRUMENTS, round_quantity_to_lots

    print("=" * 78)
    print(f"CAN A ${ACCOUNT_USD:.2f} ACCOUNT PLACE A REAL ORDER?")
    print("=" * 78)
    print("Rule, from config/instruments.round_quantity_to_lots:")
    print("  lots = floor(quantity / lot_size); if lots < 1 -> NO POSITION")
    print("So one lot is the MINIMUM executable size. Leverage changes the")
    print("notional you can control, never the minimum you must buy.\n")

    rows = []
    for symbol in sorted(INSTRUMENTS):
        price = last_close(symbol)
        if price is None:
            continue
        size = INSTRUMENTS[symbol].lot_size
        notional = size * price
        rows.append((symbol, size, price, notional))

    print(f"{'symbol':9s} {'1 lot':>10s} {'price':>12s} "
          f"{'1-lot notional':>16s} {'max lev @$1':>13s}")
    print("-" * 78)
    for symbol, size, price, notional in sorted(rows, key=lambda r: r[3]):
        max_leverage = notional / ACCOUNT_USD
        print(f"{symbol:9s} {size:10.4f} {price:12.6f} "
              f"{notional:16,.2f} {max_leverage:11.1f}x")

    print(f"\nACCOUNT SIZE NEEDED FOR EXACTLY ONE LOT, BY LEVERAGE")
    print("-" * 78)
    print("This is the number that decides feasibility. It is the account")
    print("balance needed so that one lot sits inside balance x leverage.")
    header = "symbol    " + "".join(
        f"{lev:>8}x" for lev in LEVERAGE_SCENARIOS
    )
    print(header)
    for symbol, size, price, notional in sorted(rows, key=lambda r: r[3]):
        cells = []
        for leverage in LEVERAGE_SCENARIOS:
            cells.append(f"{notional / leverage:>9,.2f}")
        print(f"{symbol:9s}" + "".join(cells))

    print(f"\nVERDICT AT ${ACCOUNT_USD:.2f}")
    print("-" * 78)
    reachable = []
    for symbol, size, price, notional in sorted(rows, key=lambda r: r[3]):
        for leverage in LEVERAGE_SCENARIOS:
            if notional <= ACCOUNT_USD * leverage:
                reachable.append((symbol, leverage, notional))
                break
    if reachable:
        for symbol, leverage, notional in reachable:
            print(f"  {symbol:9s} reachable at {leverage}x "
                  f"(1 lot = ${notional:,.2f} notional)")
    else:
        print("  NOTHING is reachable at any leverage tested.")
        cheapest = min(r[3] for r in rows)
        print(f"  Cheapest 1-lot notional is ${cheapest:,.2f}, which needs")
        print(f"  a ${cheapest:,.2f} account at 1x, or "
              f"${cheapest / max(LEVERAGE_SCENARIOS):,.2f} at "
              f"{max(LEVERAGE_SCENARIOS)}x.")

    print("\nTHE BTC QUESTION SPECIFICALLY")
    print("-" * 78)
    for symbol, size, price, notional in rows:
        if symbol != "BTCUSD":
            continue
        for leverage in (1, 10, 50, 100):
            print(f"  1 BTC lot = ${notional:,.2f} notional; "
                  f"at {leverage}x a ${ACCOUNT_USD:.2f} account controls "
                  f"${ACCOUNT_USD*leverage:,.2f} -> "
                  f"{'BUYABLE' if notional <= ACCOUNT_USD*leverage else 'REFUSED'}")
        print()
        print("  A '$1 account buying BTC with leverage' is NOT a small BTC")
        print("  position. It is either zero position, or the FULL 0.001 BTC")
        print("  lot, which at this price is the whole trade. There is no")
        print("  small version of this trade to size into.")
        # Demonstrate the actual function rather than asserting it.
        quantity = round(ACCOUNT_USD * 10 / price, 8)
        rounded = round_quantity_to_lots("BTCUSD", quantity)
        print(f"\n  verified against the real function:")
        print(f"    raw quantity ${ACCOUNT_USD:.2f} x 10 / ${price:,.2f} "
              f"= {quantity:.8f} BTC")
        print(f"    round_quantity_to_lots -> {rounded:.8f} BTC")
        print(f"    {'OPEN' if rounded > 0 else 'NO POSITION'}")
        break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())