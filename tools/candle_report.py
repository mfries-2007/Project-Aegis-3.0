"""
Candle Coverage Report
======================

Shows how many 1m candles are collected per day per symbol from
data/candles, so the 30,000-candle backtest threshold is trackable at a
glance instead of guessed from file sizes.

Reads the JSON archive (data/candles/<SYMBOL>/<resolution>.json) — the
same store CandleService backs up — and reports, per symbol:

- archive size and time span,
- candles per day for each of the recent days,
- the longest gap in the recent window (a collection-health signal),
- progress toward the backtest threshold with an ETA projection.

Usage
-----
    python -m tools.candle_report                     # 1m, last 10 days
    python -m tools.candle_report --days 30
    python -m tools.candle_report --resolution 5m
    python -m tools.candle_report --threshold 30000
    python -m tools.candle_report --symbol BTCUSD
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.paths import DATA_DIR

CANDLE_DIR = DATA_DIR / "candles"

DEFAULT_RESOLUTION = "1m"
DEFAULT_DAYS = 10
DEFAULT_THRESHOLD = 30_000
RECENT_GAP_HOURS = 6  # flag a day-hole bigger than this


def load_times(path: Path) -> list[int]:
    """Sorted candle open-times from one archive file ([] if absent)."""
    if not path.exists():
        return []
    try:
        candles = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    return sorted(int(c["time"]) for c in candles if c.get("time"))


def day_key(ts: int) -> str:
    """Local calendar day for a candle open time."""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def per_day_counts(times: list[int], days: int) -> list[tuple[str, int]]:
    """
    (day, count) for the most recent `days` calendar days that have any
    candle in the archive, newest first. Days with zero candles are
    absent — the caller surfaces them via longest_gap_hours.
    """
    buckets: dict[str, int] = {}
    for ts in times:
        buckets[day_key(ts)] = buckets.get(day_key(ts), 0) + 1
    ordered = sorted(buckets.items(), reverse=True)
    return ordered[:days]


def longest_gap_seconds(times: list[int]) -> int:
    """Largest spacing between consecutive candles, in seconds."""
    if len(times) < 2:
        return 0
    return max(b - a for a, b in zip(times, times[1:]))


def projection(times: list[int], threshold: int) -> dict:
    """
    Threshold ETA from the trailing collection rate.

    Rate = candles collected over the trailing 7 days / 7 (in days).
    ETA is None when the threshold is already met or collection is
    effectively idle.
    """
    total = len(times)
    if total >= threshold:
        return {"met": True, "eta_days": None, "rate_per_day": None}
    now = int(time.time())
    week_ago = now - 7 * 86400
    recent = sum(1 for t in times if t >= week_ago)
    rate = recent / 7.0
    if rate < 1:
        return {"met": False, "eta_days": None, "rate_per_day": round(rate, 1)}
    remaining = threshold - total
    return {
        "met": False,
        "eta_days": round(remaining / rate, 1),
        "rate_per_day": round(rate, 1),
    }


def build_report(
    candles_dir: Path = CANDLE_DIR,
    resolution: str = DEFAULT_RESOLUTION,
    days: int = DEFAULT_DAYS,
    threshold: int = DEFAULT_THRESHOLD,
) -> dict:
    """Full report dict across all symbols found under candles_dir."""
    report = {"resolution": resolution, "threshold": threshold, "symbols": {}}

    symbol_dirs = sorted(
        p for p in candles_dir.iterdir() if p.is_dir()
    ) if candles_dir.exists() else []

    for symbol_dir in symbol_dirs:
        symbol = symbol_dir.name
        times = load_times(symbol_dir / f"{resolution}.json")
        if not times:
            report["symbols"][symbol] = {"candles": 0}
            continue

        first, last = times[0], times[-1]
        gap = longest_gap_seconds(times)
        proj = projection(times, threshold)

        report["symbols"][symbol] = {
            "candles": len(times),
            "first": datetime.fromtimestamp(first).strftime("%Y-%m-%d %H:%M"),
            "last": datetime.fromtimestamp(last).strftime("%Y-%m-%d %H:%M"),
            "per_day": per_day_counts(times, days),
            "longest_gap_hours": round(gap / 3600, 1),
            "stale_minutes": round((int(time.time()) - last) / 60, 1),
            "threshold_met": proj["met"],
            "eta_days": proj["eta_days"],
            "rate_per_day": proj["rate_per_day"],
        }
    return report


def print_report(report: dict, _print=None) -> None:
    emit = _print or print
    threshold = report["threshold"]
    resolution = report["resolution"]

    emit("=" * 64)
    emit(f"CANDLE COVERAGE  ({resolution}, threshold {threshold:,})")
    emit("=" * 64)

    any_symbol = False
    for symbol, info in report["symbols"].items():
        any_symbol = True
        if not info.get("candles"):
            emit(f"\n{symbol}: no candles in the archive")
            continue

        emit(
            f"\n{symbol}: {info['candles']:,} candles "
            f"({info['first']} -> {info['last']})"
        )
        emit(
            f"  threshold : {'MET' if info['threshold_met'] else 'not yet'}"
            + (
                ""
                if info["threshold_met"]
                else (
                    f" — ~{info['eta_days']} days at "
                    f"~{info['rate_per_day']} candles/day"
                    if info["eta_days"] is not None
                    else f" — collecting ~{info['rate_per_day']}/day"
                )
            )
        )
        emit(
            f"  health    : longest gap {info['longest_gap_hours']}h, "
            f"last candle {info['stale_minutes']} min ago"
        )
        if info.get("per_day"):
            peak = max(count for _, count in info["per_day"])
            width = max(1, peak)
            emit("  per day (newest first):")
            for day, count in info["per_day"]:
                bar = "#" * max(1, round(40 * count / width))
                flag = "  <-- low day?" if count < 0.25 * peak else ""
                emit(f"    {day}  {count:>5,}  {bar}{flag}")
    if not any_symbol:
        emit(f"\nno symbol archives found under {CANDLE_DIR}")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Per-day candle coverage report from data/candles."
    )
    parser.add_argument("--resolution", default=DEFAULT_RESOLUTION)
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD)
    parser.add_argument("--symbol", default=None, help="filter to one symbol")
    args = parser.parse_args(argv)

    report = build_report(
        resolution=args.resolution,
        days=args.days,
        threshold=args.threshold,
    )
    if args.symbol:
        wanted = args.symbol.upper()
        report["symbols"] = {
            k: v for k, v in report["symbols"].items() if k == wanted
        }
    print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
