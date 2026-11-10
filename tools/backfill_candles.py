"""
Candle Backfill Tool
====================

Fills gaps in the local candle archive (data/candles + SQLite) directly
from Delta Exchange India's public historical-candles API, so backtests
and the learning database don't have to wait weeks of app uptime to
accumulate data.

What it does
------------
1. Loads the existing local archive (SQLite primary, JSON backup read
   for gap analysis only — writes always go through CandleService.save
   so both stores stay in sync).
2. Detects missing minutes inside the requested window.
3. Fetches only the missing stretches, in chunks sized for the
   exchange's page cap, with a 1-minute seam overlap so boundary
   candles can't be missed (dedup on candle time makes overlap free).
4. Merges through CandleService.save (INSERT OR REPLACE on SQLite,
   dict-by-time merge on JSON), sorts, and prints a gap report.

Usage
-----
    python -m tools.backfill_candles                          # defaults
    python -m tools.backfill_candles --symbols BTCUSD,ETHUSD
    python -m tools.backfill_candles --resolution 1m --days 60
    python -m tools.backfill_candles --resolution 1h --start 2024-02-01
    python -m tools.backfill_candles --dry-run                # report only
    python -m tools.backfill_candles --force                  # refetch all

No API keys are required: /v2/history/candles is a public endpoint and
this tool only uses public_get.

Exit codes: 0 = fully covered, 1 = gaps remain, 2 = fetch failure.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone

from exchange.market import MarketService
from market_data.candle_service import CandleService

# ---------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------

# Delta caps a single candles page at 4000 rows (~2.8 days of 1m data).
# Chunks of 2 days (2880 candles) sit safely under the cap; the seam
# overlap re-fetches the boundary minute so no candle is lost between
# two chunks.
CHUNK_SECONDS = 2 * 86400
SEAM_OVERLAP = 60  # seconds re-fetched on each chunk boundary

# Delta caps one /v2/history/candles page at 4000 rows. The window is
# sized in BARS, not days, so a 1h backfill does not spend 450 requests
# fetching 48 rows at a time. 3000 leaves room under the cap.
MAX_PAGE_ROWS = 3000


def chunk_seconds_for(step: int) -> int:
    """Largest request window that stays safely under the page cap."""
    return max(CHUNK_SECONDS, int(step) * MAX_PAGE_ROWS)

DEFAULT_DAYS = 60
DEFAULT_RESOLUTIONS = ("1m",)
# 2026-10-03: sourced from config.constants.DEFAULT_SYMBOLS rather than
# restated here. The two lists had already drifted once (this one
# omitted nothing, but a separate literal is a second place to forget
# a symbol); the autopilot roster and the backfiller must agree.
from config.constants import DEFAULT_SYMBOLS  # noqa: E402

REQUEST_PAUSE = 0.35  # seconds between API calls (public rate limits)
MAX_RETRIES = 4

# ---------------------------------------------------------------
# Pure helpers (unit-tested)
# ---------------------------------------------------------------


def resolution_seconds(resolution: str) -> int:
    """Delta resolution string -> seconds (1m, 5m, 15m, 1h, 4h, 1d)."""
    units = {"m": 60, "h": 3600, "d": 86400}
    unit = resolution[-1].lower()
    if unit not in units or not resolution[:-1].isdigit():
        raise ValueError(f"Unsupported resolution: {resolution!r}")
    return int(resolution[:-1]) * units[unit]


def align_to_step(ts: int, step: int) -> int:
    """Floor a timestamp onto the resolution grid (candles open at t)."""
    return (int(ts) // step) * step


def existing_times(candles: list) -> set[int]:
    return {int(c["time"]) for c in candles}


def expected_grid(start_ts: int, end_ts: int, step: int) -> list[int]:
    """Open times [start_ts, end_ts] on the resolution grid, ascending."""
    if end_ts < start_ts:
        return []
    return list(range(start_ts, end_ts + 1, step))


def detect_gaps(
    have: set[int],
    start_ts: int,
    end_ts: int,
    step: int,
) -> list[tuple[int, int]]:
    """
    Missing stretches as (first_missing_open, last_missing_open + step),
    ascending — half-open [start, end) intervals aligned to the grid.
    """
    wanted = expected_grid(start_ts, end_ts, step)
    missing = [t for t in wanted if t not in have]

    gaps: list[tuple[int, int]] = []
    for t in missing:
        if gaps and t <= gaps[-1][1]:
            # contiguous with the previous gap: extend it
            gaps[-1] = (gaps[-1][0], t + step)
        else:
            gaps.append((t, t + step))
    return gaps


def chunk_fetches(
    gaps: list[tuple[int, int]],
    step: int,
    chunk_seconds: int = CHUNK_SECONDS,
    seam: int = SEAM_OVERLAP,
) -> list[tuple[int, int]]:
    """
    Expand gaps into fetch windows [win_start, win_end] covering every
    missing minute, sliced into exchange-sized chunks with a seam
    overlap on every boundary.

    A window is `seam` seconds wider on each side than the gap itself,
    so a chunk break landing exactly at the gap edge cannot strand the
    boundary candle in a "not missing, not fetched" limbo.
    """
    fetches: list[tuple[int, int]] = []
    for gap_start, gap_end in gaps:
        win_start = align_to_step(gap_start - seam, step)
        win_end = align_to_step(gap_end - step + seam, step) + step - 1
        # walk the window in chunk_seconds slices
        cursor = win_start
        while cursor <= win_end:
            fetches.append((cursor, min(cursor + chunk_seconds - 1, win_end)))
            cursor += chunk_seconds
    return fetches


def merge_candles(existing: list, incoming: list) -> tuple[list, int]:
    """
    Merge incoming candles over existing by candle time (newer wins),
    returning (ascending merged list, count of newly added rows).
    """
    merged: dict[int, dict] = {int(c["time"]): c for c in existing}
    before = len(merged)
    for candle in incoming:
        merged[int(candle["time"])] = candle
    added = len(merged) - before
    return sorted(merged.values(), key=lambda c: int(c["time"])), added


def summarize_coverage(
    candles: list,
    start_ts: int,
    end_ts: int,
    step: int,
) -> dict:
    """Coverage statistics over the requested window."""
    have = existing_times(candles)
    wanted = expected_grid(start_ts, end_ts, step)
    present = sum(1 for t in wanted if t in have)
    total = len(wanted)
    return {
        "expected": total,
        "present": present,
        "missing": total - present,
        "coverage_pct": round(100.0 * present / total, 2) if total else 100.0,
        "first": min(have) if have else None,
        "last": max(have) if have else None,
    }


# ---------------------------------------------------------------
# Networking
# ---------------------------------------------------------------


def fetch_window(
    market: MarketService,
    symbol: str,
    resolution: str,
    start_ts: int,
    end_ts: int,
) -> list:
    """
    Fetch one window with retries and exponential backoff.

    The API returns rows newest-first and caps the page size; both are
    handled here — rows are reversed to ascending and every window is
    chunk-sized (see chunk_fetches) to stay under the cap.
    """
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            rows = market.candles(symbol, resolution, start_ts, end_ts)
            if not rows:
                return []
            # Normalize to ascending time; keep the last (freshest)
            # occurrence of any duplicated time from overlapping fetches.
            rows = sorted(
                {int(r["time"]): r for r in rows}.values(),
                key=lambda c: int(c["time"]),
            )
            return rows
        except Exception as exc:  # noqa: BLE001 - network layer
            last_error = exc
            wait = REQUEST_PAUSE * (2 ** (attempt - 1))
            print(
                f"    fetch {symbol} {resolution} "
                f"window {start_ts} -> {end_ts} failed "
                f"(attempt {attempt}/{MAX_RETRIES}): {exc}"
            )
            if attempt < MAX_RETRIES:
                time.sleep(wait)
    raise RuntimeError(
        f"Fetch failed after {MAX_RETRIES} attempts "
        f"({symbol} {resolution} window {start_ts} -> {end_ts}): {last_error}"
    )


def backfill_symbol(
    market: MarketService,
    service: CandleService,
    symbol: str,
    resolution: str,
    days: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    start_ts: int | None = None,
    end_ts: int | None = None,
) -> dict:
    """
    Backfill one symbol/resolution. Returns a summary dict for reporting.
    """
    step = resolution_seconds(resolution)
    if end_ts is None:
        now_aligned = align_to_step(int(time.time()), step)
        # Window closes at the last FULLY closed candle; the forming candle
        # belongs to the live app, not the archive.
        end_ts = align_to_step(now_aligned - step, step)
    else:
        end_ts = align_to_step(int(end_ts), step)

    if start_ts is not None:
        start_ts = align_to_step(int(start_ts), step)
        window_days = (end_ts - start_ts) / 86400
    else:
        window_days = DEFAULT_DAYS if days is None else int(days)
        start_ts = align_to_step(end_ts - int(window_days) * 86400, step)

    chunk_seconds = chunk_seconds_for(step)

    print(f"\n=== {symbol} {resolution} ===")
    print(
        f"window: {datetime.fromtimestamp(start_ts, tz=timezone.utc):%Y-%m-%d %H:%M} -> "
        f"{datetime.fromtimestamp(end_ts, tz=timezone.utc):%Y-%m-%d %H:%M} UTC "
        f"({window_days:.1f} days, {step}s resolution)"
    )

    existing = service.load(symbol, resolution)
    have = existing_times(existing)
    print(f"local archive: {len(existing)} candles")

    if force:
        gaps = [(start_ts, end_ts + step)]
        print("force mode: refetching the whole window")
    else:
        gaps = detect_gaps(have, start_ts, end_ts, step)

    if not gaps:
        print("no gaps found — archive is complete for this window")
        return {
            "symbol": symbol,
            "resolution": resolution,
            "before": len(existing),
            "added": 0,
            "gaps_before": 0,
            "gaps_after": 0,
            "fetches": 0,
            "status": "complete",
        }

    gap_minutes = sum(
        (g_end - g_start) // step for g_start, g_end in gaps
    )
    print(
        f"gaps: {len(gaps)} stretches, {gap_minutes} candles missing "
        f"({100.0 * gap_minutes / max(1, (end_ts - start_ts) // step + 1):.1f}% of window)"
    )
    if len(gaps) <= 10:
        for g_start, g_end in gaps:
            fmt = lambda t: datetime.fromtimestamp(t, tz=timezone.utc).strftime(
                "%Y-%m-%d %H:%M"
            )
            print(f"    {fmt(g_start)} -> {fmt(g_end - step)} UTC")

    fetches = chunk_fetches(gaps, step, chunk_seconds=chunk_seconds)
    print(
        f"fetch plan: {len(fetches)} request(s) of <= "
        f"{chunk_seconds // 3600}h each "
        f"(<= {MAX_PAGE_ROWS} bars)"
    )

    if dry_run:
        print("dry run: nothing fetched or written")
        return {
            "symbol": symbol,
            "resolution": resolution,
            "before": len(existing),
            "added": 0,
            "gaps_before": len(gaps),
            "gaps_after": None,
            "fetches": len(fetches),
            "status": "dry-run",
        }

    # ---- fetch + merge ----
    incoming: dict[int, dict] = {}
    for i, (win_start, win_end) in enumerate(fetches, 1):
        rows = fetch_window(market, symbol, resolution, win_start, win_end)
        for row in rows:
            incoming[int(row["time"])] = row
        print(
            f"    [{i:>3}/{len(fetches)}] "
            f"{datetime.fromtimestamp(win_start, tz=timezone.utc):%m-%d %H:%M} -> "
            f"{datetime.fromtimestamp(win_end, tz=timezone.utc):%m-%d %H:%M} UTC"
            f": {len(rows)} rows"
        )
        time.sleep(REQUEST_PAUSE)

    fetched = list(incoming.values())
    if not fetched:
        print("WARNING: exchange returned no rows for the gap stretches")
        return {
            "symbol": symbol,
            "resolution": resolution,
            "before": len(existing),
            "added": 0,
            "gaps_before": len(gaps),
            "gaps_after": len(gaps),
            "fetches": len(fetches),
            "status": "no-data",
        }

    merged, added = merge_candles(existing, fetched)

    # Persist through CandleService so SQLite AND the JSON archive stay
    # in sync (it writes both, dedup by candle time).
    #
    # `save()` returns None and swallows every exception (a persist
    # thread must never die), so its silence is not a result. Measured
    # against the archive instead.
    service.save(symbol, resolution, merged)

    # ---- verify ----
    after = service.load(symbol, resolution)
    landed = max(0, len(after) - len(existing))
    remaining = detect_gaps(existing_times(after), start_ts, end_ts, step)
    coverage = summarize_coverage(after, start_ts, end_ts, step)

    # Two numbers, because they can differ and the difference is the
    # whole point. `added` is what we meant to write; `landed` is what
    # is actually in the archive.
    if landed == added:
        print(
            f"merged: +{landed} new candles "
            f"({len(existing)} -> {len(after)} in archive)"
        )
    else:
        print(
            f"merged: INTENDED +{added}, LANDED +{landed} "
            f"({len(existing)} -> {len(after)} in archive)"
        )
        print(
            "  !! the persist did not take. The archive is unchanged, "
            "so this gap will still be here next run. Usual cause: "
            "another process holds the SQLite write lock "
            "('database is locked'); CandleService.save() logs the "
            "reason to the 'aegis.candles' logger and does not raise."
        )
    print(
        f"coverage in window: {coverage['present']}/{coverage['expected']} "
        f"= {coverage['coverage_pct']}%"
    )
    if remaining:
        preview = ", ".join(
            f"{datetime.fromtimestamp(g[0], tz=timezone.utc):%m-%d %H:%M}"
            for g in remaining[:5]
        )
        print(
            f"remaining gaps: {len(remaining)} stretches "
            f"(first: {preview}...)"
        )
        status = "gaps-remain"
    else:
        print("remaining gaps: none — window fully covered")
        status = "complete"

    return {
        "symbol": symbol,
        "resolution": resolution,
        "before": len(existing),
        "added": added,
        "gaps_before": len(gaps),
        "gaps_after": len(remaining),
        "fetches": len(fetches),
        "status": status,
    }


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill missing candles from Delta Exchange into data/candles."
    )
    parser.add_argument(
        "--symbols",
        default=",".join(DEFAULT_SYMBOLS),
        help="comma-separated symbols (default: BTCUSD,ETHUSD,SOLUSD,DOGEUSD)",
    )
    parser.add_argument(
        "--resolution",
        default=",".join(DEFAULT_RESOLUTIONS),
        help="comma-separated resolutions, e.g. 1m or 1m,5m (default: 1m)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help=f"how many days back to cover (default: {DEFAULT_DAYS})",
    )
    parser.add_argument(
        "--start",
        help="explicit window start, YYYY-MM-DD (UTC); overrides --days",
    )
    parser.add_argument(
        "--end",
        help="explicit window end, YYYY-MM-DD (UTC); default is now",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report gaps and fetch plan without writing anything",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="refetch the whole window instead of only missing stretches",
    )
    args = parser.parse_args(argv)

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    resolutions = [r.strip() for r in args.resolution.split(",") if r.strip()]

    market = MarketService()
    service = CandleService()

    start_ts = None
    end_ts = None
    if args.start:
        start_ts = int(
            datetime.strptime(args.start, "%Y-%m-%d")
            .replace(tzinfo=timezone.utc)
            .timestamp()
        )
    if args.end:
        end_ts = int(
            datetime.strptime(args.end, "%Y-%m-%d")
            .replace(tzinfo=timezone.utc)
            .timestamp()
        )

    exit_code = 0
    started = time.time()
    for symbol in symbols:
        for resolution in resolutions:
            try:
                summary = backfill_symbol(
                    market,
                    service,
                    symbol,
                    resolution,
                    days=args.days,
                    dry_run=args.dry_run,
                    force=args.force,
                    start_ts=start_ts,
                    end_ts=end_ts,
                )
            except RuntimeError as exc:
                print(f"FATAL: {exc}")
                exit_code = 2
                continue

            if summary["status"] == "gaps-remain":
                exit_code = 1
            elif summary["status"] == "no-data" and exit_code == 0:
                exit_code = 1

    elapsed = time.time() - started
    print(f"\ndone in {elapsed:.1f}s (exit {exit_code})")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
