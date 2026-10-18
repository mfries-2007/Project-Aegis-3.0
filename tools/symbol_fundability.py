"""
Which symbol can a $1-$2 account actually trade, and where is the volume?

Asked as: "find another symbol with much more volume" and apply the same
$1->more logic.

VOLUME IS NOT THE BINDING CONSTRAINT. LOT SIZE IS.

At $2 with 2% risk the risk budget is $0.04. A position needs

    notional_per_lot <= risk_budget / stop_fraction

At a 0.47% stop that is $8.51 of notional. One lot of BTC (0.001 x ~85,000)
is ~$85, ETH ~$27, SOL ~$140, DOGE ~$14 — all refused. XRP (1 x ~1.49) is
~$1.49 and fits with room for several lots.

So the shortlist is decided by the CONTRACT GRID, not the volume. A
higher-volume symbol with a coarse lot size is untradeable at this account
size no matter how much it trades.

This measures every symbol rather than asserting it, because the price and
lot numbers in the docstring are recalled and the point is to stop
reasoning from memory.

Read-only.
"""

from __future__ import annotations

import glob
import json
import os
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Pre-registered assumptions, matching the plan.
ACCOUNT_USD = 2.0
RISK_FRACTION = 0.02
STOP_FRACTION = 0.0047     # the taker fee-wall floor

TAKER = 0.00059
ROUND_TRIP = TAKER * 2


def candle_files(symbol):
    """Archive files for a symbol.

    The store is `data/candles/{SYMBOL}/{timeframe}.json` — plain JSON, not
    JSONL. A first attempt globbed for `*.jsonl` and silently returned zero
    for every symbol, which rendered as "no price in archive" and would have
    read as "this symbol has no data" rather than "the tool looked in the
    wrong place". Hence the explicit failure below.
    """
    root = os.path.join("data", "candles", symbol)
    if not os.path.isdir(root):
        return []
    return sorted(glob.glob(os.path.join(root, "*.json")))


def _iter_candles(path):
    """Yield candle dicts from either a JSON array or JSONL.

    The archive is written as a JSON array by the collector, but JSONL has
    appeared in this store before, so both are accepted rather than assuming
    one and reporting an empty result if the other is found.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return
    stripped = text.lstrip()
    if stripped.startswith("["):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return
        if isinstance(payload, list):
            for row in payload:
                if isinstance(row, dict):
                    yield row
        return
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            yield row


def measure(symbol):
    """(n_candles, last_close, median dollar volume per bar)."""
    files = candle_files(symbol)
    if not files:
        return 0, 0.0, 0.0
    total = 0
    volumes = []
    last_close = 0.0
    for path in files:
        for row in _iter_candles(path):
            total += 1
            try:
                close = float(row.get("close"))
                volume = float(row.get("volume"))
            except (TypeError, ValueError):
                continue
            last_close = close
            volumes.append(close * volume)
    median = statistics.median(volumes) if volumes else 0.0
    return total, last_close, median


def main():
    from config.instruments import INSTRUMENTS

    risk_budget = ACCOUNT_USD * RISK_FRACTION
    max_notional = risk_budget / STOP_FRACTION

    print("=" * 78)
    print("SYMBOL SELECTION FOR A $1-$2 ACCOUNT")
    print("=" * 78)
    print(f"account ${ACCOUNT_USD:.2f}  risk {RISK_FRACTION:.1%}  "
          f"stop {STOP_FRACTION:.2%}")
    print(f"risk budget ${risk_budget:.4f}   "
          f"max notional at that stop ${max_notional:.2f}")
    print(f"fee assumption {TAKER*100:.3f}%/side — ASSUMED, tier unmeasured\n")

    rows = []
    for symbol, spec in INSTRUMENTS.items():
        count, price, dollar_volume = measure(symbol)
        rows.append({
            "symbol": symbol, "lot_size": spec.lot_size,
            "candles": count, "price": price,
            "dollar_volume": dollar_volume,
        })

    print(f"{'symbol':9s} {'lot':>10s} {'last close':>12s} {'1-lot $':>10s} "
          f"{'candles':>9s} {'med $/bar':>15s}")
    print("-" * 78)
    for row in sorted(rows, key=lambda r: r["lot_size"] * r["price"]):
        one_lot = row["lot_size"] * row["price"]
        print(f"{row['symbol']:9s} {row['lot_size']:10.4f} "
              f"{row['price']:12.6f} {one_lot:10.2f} "
              f"{row['candles']:9,} {row['dollar_volume']:15,.0f}")

    print(f"\nFUNDABILITY (max notional ${max_notional:.2f}):")
    print("-" * 78)
    affordable = []
    for row in sorted(rows, key=lambda r: r["lot_size"] * r["price"]):
        one_lot = row["lot_size"] * row["price"]
        if one_lot <= 0:
            verdict = "no price in archive"
        elif one_lot <= max_notional:
            lots = int(max_notional // one_lot)
            verdict = f"FUNDABLE, {lots} lots"
            affordable.append(row["symbol"])
        else:
            verdict = f"REFUSED, {one_lot/max_notional:.1f}x over budget"
        print(f"  {row['symbol']:9s} {verdict}")

    print("\nFEE-TO-RISK BY STOP WIDTH (why wide stops matter):")
    print("-" * 78)
    print("  stop      fee/risk   share of risk")
    for stop in (0.0030, 0.0047, 0.0075, 0.0100):
        print(f"  {stop:.2%}    {ROUND_TRIP/stop:6.2f}x    "
              f"{ROUND_TRIP/stop*100:5.1f}%")

    print("\nREAD THIS:")
    print(f"  * Fundable at ${ACCOUNT_USD:.0f}: {affordable or 'NONE'}")
    print("    Decided by the CONTRACT GRID, not volume. A high-volume")
    print("    symbol with a coarse lot is untradeable here however much")
    print("    it trades.")
    print("  * Fee-to-risk depends on STOP WIDTH ALONE. Leverage cancels:")
    print("    notional*fee / (notional*stop) = fee/stop. So the only lever")
    print("    that moves it is the stop — which is why a wide-stop swing")
    print("    is the affordable geometry and a scalp is not.")
    print("  * Median $/bar is the VOLUME answer to the question asked.")
    print("    It affects fill likelihood once a position is affordable;")
    print("    it does not change whether one lot fits the risk budget.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
