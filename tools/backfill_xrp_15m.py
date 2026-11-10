"""Backfill XRPUSD 15m from the 5m archive (2026-11-04).

The archive has 1m for ~404 days and 5m for ~415 days, but 15m only for
~61 days -- the 15m series is simply under-collected, which caps every
15m claim in the book at two months. Aggregating the 5m bars three at a
time is not an approximation of the exchange's 15m bar; it is the same
bar, computed from the same OHLCV (open = first open, high = max, low =
min, close = last close, volume = sum).

Existing 15m bars WIN over derived ones: the collector's bars are what
the live scanner will see, so a derived bar must never silently replace
one the venue served. Only missing timestamps are filled.

    python tools/backfill_xrp_15m.py            # write
    python tools/backfill_xrp_15m.py --dry-run  # report only
"""

import os
import sys
from datetime import timezone, datetime

# Tools run as scripts, so the repository root must be importable.
sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

from market_data.candle_service import CandleService  # noqa: E402

SYMBOL = "XRPUSD"
SOURCE = "5m"
TARGET = "15m"
TARGET_SECONDS = 15 * 60
SOURCE_SECONDS = 5 * 60

DRY = "--dry-run" in sys.argv


def key(candle):
    """The TARGET bucket a source bar belongs to."""
    return (int(candle["time"]) // TARGET_SECONDS) * TARGET_SECONDS


def aggregate(source):
    buckets = {}
    order = []
    for candle in source:
        t = key(candle)
        bar = buckets.get(t)
        if bar is None:
            buckets[t] = {
                "time": t,
                "open": float(candle["open"]),
                "high": float(candle["high"]),
                "low": float(candle["low"]),
                "close": float(candle["close"]),
                "volume": float(candle.get("volume", 0.0) or 0.0),
            }
            order.append(t)
            continue
        bar["high"] = max(bar["high"], float(candle["high"]))
        bar["low"] = min(bar["low"], float(candle["low"]))
        bar["close"] = float(candle["close"])
        bar["volume"] += float(candle.get("volume", 0.0) or 0.0)
    return [buckets[t] for t in order]


def main():
    service = CandleService()
    source = service.load(SYMBOL, SOURCE)
    existing = service.load(SYMBOL, TARGET)
    if not source:
        print(f"no {SOURCE} bars for {SYMBOL}; nothing to derive from")
        return 1

    derived = aggregate(source)
    present = {int(c["time"]) for c in existing}

    # A derived bar is only complete if all three source bars exist. A
    # partial bucket (the forming edge of the archive) would be a
    # plausible-looking bar with the wrong high/low, so it is dropped.
    counts = {}
    for candle in source:
        t = key(candle)
        counts[t] = counts.get(t, 0) + 1
    complete = [b for b in derived if counts.get(b["time"], 0) >= 3]

    missing = [b for b in complete if int(b["time"]) not in present]

    f = lambda t: datetime.fromtimestamp(int(t), timezone.utc).strftime(
        "%Y-%m-%d %H:%M"
    )
    print(f"{SOURCE}: {len(source)} bars")
    print(f"{TARGET} existing: {len(existing)} bars")
    print(f"{TARGET} derived (complete buckets): {len(complete)}")
    print(f"{TARGET} to insert: {len(missing)}")
    if missing:
        print(f"  range {f(missing[0]['time'])} -> {f(missing[-1]['time'])}")

    if not missing or DRY:
        print("dry run / nothing to do")
        return 0

    service.database.save_many(SYMBOL, TARGET, missing)

    after = service.load(SYMBOL, TARGET)
    print(f"{TARGET} after: {len(after)} bars")
    if after:
        print(
            f"  span {f(after[0]['time'])} -> {f(after[-1]['time'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
