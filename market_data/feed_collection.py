"""Collect the symbols we trade at the cadence the entry guard demands.

THE MISMATCH
------------
`execution/feed_health.py` refuses an entry on a 1m bar older than
`DEFAULT_MAX_STALE_SECONDS` (300 s). That contract is right for a symbol
the loop actually trades: an order decided on a five-minute-old price is
an order at a price that may not exist. It is the measured lesson of the
2026-10-13 incident, where five of six archives were three days old and
one `ready` away from being traded.

But the COLLECTION of a symbol was a side effect of who happened to be
scanning it. `always_on_scanner` rotates over `FOCUS_SYMBOLS` (default
XRPUSD alone) and is the only continuously-running caller of
`CandleService.history()` -- the only thing that fetches AND persists
candles. Every other roster symbol was refreshed only by the hourly
`AEGIS_CandleBackfill` task.

Measured 2026-10-15, against the real 1m bars:

    XRPUSD     114 s   healthy
    DOGEUSD   1613 s   feed_stale
    PAXGUSD   1615 s   feed_stale
    BTCUSD    1670 s   feed_stale
    ETHUSD    1671 s   feed_stale
    SOLUSD    1672 s   feed_stale

DOGEUSD is ALLOWLISTED for real orders and it was tradeable for roughly
the five minutes after each hourly backfill, and refused for the other
fifty-five. The guard was not wrong. The collection cadence was.

WHY NOT JUST WIDEN THE GUARD
----------------------------
Raising `DEFAULT_MAX_STALE_SECONDS` to an hour makes the two numbers
agree, and it is the wrong fix twice over:

  * It accepts an hour-old price as the basis for a NEW live order,
    which is the exact shape of the incident the guard exists for. The
    2026-10-13 bars were three days old; an hour is 1/72nd of that, not
    a different kind of thing.
  * It makes the guard's verdict depend on a number chosen to match a
    scheduler's interval. The next time the cadence changes -- and it
    has changed once already, 3600 -> 7200 in
    `app/services/boot_health_gate.py` -- the guard is silently either
    wrong or red-by-default, and nothing connects the two.

So the guard keeps its 300 s, and the COLLECTION moves instead: fetch
what you trade, at the cadence you trade it.

WHY DEMAND-DRIVEN, FROM THE GUARD'S OWN BUDGET
----------------------------------------------
`max_age_seconds` is passed in by the caller as the guard's budget, and
the collector fetches exactly when the archive has fallen far enough
behind that budget to need it. The staleness contract and the
collection cadence are one fact seen twice, so they cannot drift: a
future change to the budget moves the collection with it, in the same
direction, with no second constant to forget. Restating the budget here
as its own number is how the mismatch happened in the first place.

It is also why this is cheap. A symbol whose archive is already inside
the budget is NOT re-fetched, so the steady-state request rate is one
window per `refresh_at_fraction` of the budget -- not one per cycle.

LAYERING
--------
`max_age_seconds` is an ARGUMENT rather than an import of
`execution.feed_health`: `market_data` sits below `execution` and must
not reach up into it. Only the trade loop legitimately knows both.
Likewise the archive-age probe reads `CandleService.database`
(`latest_bar_time`, an index probe) rather than being handed a number,
so there is exactly one definition of "how old is this series".

NO WRITE-VISIBILITY RACE
------------------------
`CandleService.history()` persists on a daemon thread, deliberately --
the save is off the tick's hot path precisely so it can afford to wait.
So "fetch, then re-read the archive" is a race: the guard would read the
very bar the fetch was meant to replace, and the mismatch would look
fixed while behaving unchanged. The fetched rows are therefore returned
to the caller and used DIRECTLY; persistence stays with `history()`,
where it already was, and the archive still advances for every other
consumer.

A FETCH IS NOT AN ARCHIVE WRITE
-------------------------------
Because persistence happens on that daemon thread, "rows returned" and
"rows added" are two different facts, and only the second is what the rest
of the system reads (backfills, the hourly task, every other consumer of
`latest_bar_time`). Measured 2026-10-16: PAXGUSD 1m fetched 999 rows,
the writer died on `database is locked` after three attempts, the archive
stayed 3716 s old -- and the report still said `fetched`. The report now
carries `archived` per resolution, confirmed against `latest_bar_time`
with a bounded wait (`_confirm_archived`), and the run surfaces a
not-landed fetch as loudly as a failed one. The guard's DECISION still
uses the returned rows directly (see above); this is about every other
reader being able to tell a live archive from a frozen one.
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger("aegis.feed.collect")

# 1m drives the entry guard and the analysis; 5m/15m are the higher
# timeframes that same analysis reads. All three, because a fresh 1m
# beside a two-hour-old 15m is a regime read from a different market.
DEFAULT_RESOLUTIONS = ("1m", "5m", "15m")

# Fetch once the archive is this far through the guard's budget.
#
# HALF the budget, not all of it. The clock advances between the fetch
# and the guard's verdict, and a series served at 95% of its budget is
# refused by the guard it was fetched to satisfy -- which is the
# red-by-design health check this repo has already paid for once. Half
# leaves room for the fetch itself and two cycles of slack.
DEFAULT_REFRESH_AT_FRACTION = 0.5

# Floor on the gap between two ATTEMPTS for one symbol.
#
# Without it a failing fetch is retried every cycle (30 s), which turns
# the guard's own outage handling into a background request storm during
# exactly the period the scanner's exponential backoff exists to quiet.
# The attempt stamp is written BEFORE the fetch, so a slow or hanging
# request cannot be re-entered either.
DEFAULT_MIN_REFETCH_SECONDS = 45.0

# How long `refresh()` waits, after a fetch, for the writer thread to land the
# rows before the report calls them not-landed. Covers the contended-but-
# successful writer (~2.25 s of `database is locked` backoff plus the save) with
# margin, and stays far below a cycle so a PERSISTENTLY failing writer cannot
# stall the scanner: the whole point is to report the dead writer quickly
# (2026-10-16, PAXGUSD 1m), not to wait out its full retry ladder.
DEFAULT_LANDING_WAIT_SECONDS = 3.0

# Poll interval during that wait: the writer is a daemon thread that has
# typically finished by the first or second probe.
DEFAULT_LANDING_POLL_SECONDS = 0.1

# The same window `always_on_scanner` requests. Deliberately identical:
# two callers asking for different spans of the same series is how the
# summaries analysed here start disagreeing with those analysed by the
# scanner for the same minute.
HISTORY_WINDOW_MINUTES = 1000


def overlay_recent(archive, fetched):
    """`fetched` wins on a shared bar time; result ascending by time.

    The same operation as `tools/backfill_candles.merge_candles`, and
    deliberately not imported from there: that module is a CLI script
    that imports `market_data.candle_service`, so reaching back into it
    from here would invert the layering and risk an import cycle. Six
    lines is the cheaper side of that trade.
    """
    if not fetched:
        return list(archive or [])
    merged = {}
    for row in archive or []:
        merged[int(row.get("time") or 0)] = row
    for row in fetched:
        merged[int(row.get("time") or 0)] = row
    return sorted(merged.values(), key=lambda row: int(row.get("time") or 0))


class FeedCollector:
    """Fetch a symbol's bars when the entry guard's budget requires it.

    One instance per run. `refresh()` is called once per cycle with the
    run's roster and the guard's budget; `rows_for()` then serves the
    series to decide on.

    PURPOSE (the trade-off this exists for)
    ---------------------------------------
    `always_on_scanner` rotates over `FOCUS_SYMBOLS` (default XRPUSD) and
    is the only continuously-running caller of `CandleService.history()` --
    the only thing that fetches AND persists candles. A symbol that is NOT
    focus-scanned only gets its archive advanced when something fetches it.

    The live order path's allowlist is NOT the same as the focus list: the
    scanner may rotate over one symbol while the order path authorises
    several. An allowlisted non-focus symbol (e.g. DOGEUSD under the
    2026-10-15 roster) was — before this file — tradeable for about five
    minutes after each hourly backfill and stale for the other fifty-five,
    because its archive only advanced on the hourly backfill. The guard was
    right (300 s); the archive was wrong (3600 s behind most of the time).

    This class is the fix that is NOT "widen the guard": it fetches the
    symbol at the cadence the guard demands (half the guard's budget, passed
    in as the budget itself), so the archive stays inside what the guard
    reads. The staleness contract and the collection cadence are one fact
    seen twice, so a future change to the budget moves the collection with
    it and cannot drift. See tools/test_feed_live_allowlist.py for the test
    that fails if that relationship breaks.

    LAYERING: `max_age_seconds` is an ARGUMENT, not an import of
    `execution.feed_health`. `market_data` sits below `execution` and must
    not reach up into it; only the trade loop legitimately knows both. The
    list of symbols that actually need this (live-allowlisted but not
    focus-scanned) is owned by the collector's own test, not by this file,
    so `market_data` never imports the allowlist or the focus list either.
    """

    # One instance per run. `refresh()` is called once per cycle with the
    # run's roster and the guard's budget; `rows_for()` then serves the
    # series to decide on.

    def __init__(
        self,
        *,
        service=None,
        resolutions=DEFAULT_RESOLUTIONS,
        refresh_at_fraction=DEFAULT_REFRESH_AT_FRACTION,
        min_refetch_seconds=DEFAULT_MIN_REFETCH_SECONDS,
        landing_wait_seconds=DEFAULT_LANDING_WAIT_SECONDS,
    ):
        # Lazy by default: constructing the collector must not open a
        # SQLite connection or build an HTTP client, because `AutopilotRun`
        # is constructed in tests and in `--preflight-only` runs that
        # never fetch anything.
        self._service = service
        self.resolutions = tuple(resolutions)
        self.refresh_at_fraction = float(refresh_at_fraction)
        self.min_refetch_seconds = float(min_refetch_seconds)
        self.landing_wait_seconds = float(landing_wait_seconds)
        # {symbol: {resolution: [rows]}} for the CURRENT cycle only. It
        # is cleared on every refresh, so a symbol that drops out of the
        # roster cannot leave yesterday's bars behind for a later cycle
        # to decide on.
        self._fetched = {}
        self._last_attempt = {}
        # Symbols the loop may decide on that the archive does not advance
        # for on its own because they are not focus-scanned. These are the
        # symbols this collector is actually bringing fresh: not the whole
        # roster, not the focus list, not the live allowlist — the
        # intersection of "may be decided on" and "archive does not
        # advance unless we fetch it". Ownership stays in the test, so
        # this file never imports the allowlist or the focus list.
        self._candidate_symbols = frozenset()

    @property
    def service(self):
        if self._service is None:
            from market_data.candle_service import CandleService

            self._service = CandleService()
        return self._service

    # ------------------------------------------------------- collection

    def refresh(self, symbols, *, max_age_seconds, at=None):
        """Fetch the stale symbols in `symbols`. Never raises.

        Returns `{symbol: report}` where each report carries a `state`
        of `fresh` (inside the budget, nothing fetched), `fetched`,
        `failed`, or `throttled` (a recent attempt has not cleared yet),
        plus the per-resolution archive ages that produced it. A report
        that returned rows also carries `archived`: which fetches actually
        LANDED in the archive, so "fetched" and "archived" are never
        reported as one fact (measured 2026-10-16: PAXGUSD 1m read
        `fetched` out of a 999-row response while `database is locked`
        left the archive 3716 s old).

        `symbols` is the loop's roster (everything it may decide on). The
        collector still checks every symbol's archive age, because a symbol
        that drops out of the candidate set may still be stale from a
        previous cycle; but only the candidate subset is what this class
        exists to keep tradeable at the guard cadence.
        """
        now = float(at if at is not None else time.time())
        self._fetched = {}
        report = {}
        for symbol in symbols:
            try:
                report[symbol] = self._refresh_symbol(
                    symbol, max_age_seconds, now
                )
            except Exception as error:  # noqa: BLE001 - never break a cycle
                logger.warning(
                    "feed collection failed for %s: %s", symbol, error
                )
                report[symbol] = {
                    "symbol": symbol,
                    "state": "failed",
                    "errors": {"*": f"{type(error).__name__}: {error}"},
                }
        return report

    def _refresh_symbol(self, symbol, max_age_seconds, now):
        refresh_after = max(
            0.0, float(max_age_seconds) * self.refresh_at_fraction
        )

        ages = {}
        behind = []
        for resolution in self.resolutions:
            age = self._archive_age(symbol, resolution, now)
            ages[resolution] = age
            # None is UNKNOWN (no rows, or an unreadable probe), and
            # unknown is not fresh -- the same direction `bar_age_seconds`
            # and `FeedHealth` already take. A series we have never seen
            # is a series that has to be fetched.
            if age is None or age > refresh_after:
                behind.append(resolution)

        if not behind:
            return {"symbol": symbol, "state": "fresh", "ages": ages}

        attempted = self._last_attempt.get(symbol)
        if attempted is not None and now - attempted < self.min_refetch_seconds:
            return {"symbol": symbol, "state": "throttled", "ages": ages}

        # Stamped BEFORE the fetch: a request that hangs must not be
        # re-entered on the next cycle while it is still outstanding.
        self._last_attempt[symbol] = now

        start = int(now) - HISTORY_WINDOW_MINUTES * 60
        end = int(now)
        fetched = {}
        errors = {}
        for resolution in behind:
            try:
                rows = self.service.history(
                    symbol, resolution, start, end
                ) or []
            except Exception as error:  # noqa: BLE001 - per-resolution
                errors[resolution] = f"{type(error).__name__}: {error}"
                continue
            if rows:
                fetched[resolution] = rows
            else:
                errors[resolution] = "no rows returned"

        archived = {}
        if fetched:
            self._fetched[symbol] = fetched
            # Rows returned and rows ADDED are two different facts:
            # the writer is a daemon thread (see _confirm_archived).
            archived = self._confirm_archived(symbol, fetched)

        return {
            "symbol": symbol,
            "state": "fetched" if fetched else "failed",
            "ages": ages,
            "fetched": {
                resolution: len(rows)
                for resolution, rows in fetched.items()
            },
            "archived": archived,
            "errors": errors,
        }

    def _confirm_archived(self, symbol, fetched):
        """Did the rows a fetch returned actually land in the archive?

        `CandleService.history()` returns the API response and hands
        persistence to a daemon thread, so a fetch SUCCEEDING and the
        archive ADVANCING are two different facts -- and only the second
        is what every consumer other than this collector reads.

        Measured 2026-10-16, PAXGUSD 1m: 999 rows fetched, the writer
        died on `database is locked` after 3 attempts, the archive stayed
        3716 s old, and the report said "fetched". A report that cannot
        say "fetched but never archived" buries exactly the failure an
        operator is looking for.

        The wait is bounded (`landing_wait_seconds`): the writer may still
        be in flight, but a dead writer has to be reported quickly rather
        than waited out. The probe is last-known-bar time again, so
        "did it land" and "how old is this series" stay one definition.

        Returns {resolution: bool} for the fetched resolutions; False is
        logged with the archive age that proves it. What the guard DECIDES
        is unaffected -- `rows_for()` serves the returned rows either
        way -- but a not-landed fetch leaves every OTHER archive reader
        stale, and that has to be visible rather than implied.
        """
        target = {
            resolution: max(int(row.get("time") or 0) for row in rows)
            for resolution, rows in fetched.items()
        }
        pending = dict(target)
        result = {}
        deadline = time.monotonic() + self.landing_wait_seconds
        while pending:
            for resolution in list(pending):
                newest = self._latest_bar_time(symbol, resolution)
                if newest is not None and newest >= target[resolution]:
                    result[resolution] = True
                    del pending[resolution]
            if not pending:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(DEFAULT_LANDING_POLL_SECONDS, remaining))

        now = time.time()
        for resolution in pending:
            result[resolution] = False
            age = self._archive_age(symbol, resolution, now)
            logger.warning(
                "fetch did not land in the archive (%s %s): %d row(s) "
                "returned, archive still at %s",
                symbol, resolution, len(fetched[resolution]),
                "unknown" if age is None else f"{age:.0f}s old",
            )
        return result

    def _latest_bar_time(self, symbol, resolution):
        """The archive's newest bar time, or None if unknown/unreadable."""
        try:
            newest = self.service.database.latest_bar_time(
                symbol, resolution
            )
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "could not read archive age (%s %s): %s",
                symbol, resolution, error,
            )
            return None
        if newest is None:
            return None
        return float(newest)

    def _archive_age(self, symbol, resolution, now):
        """Seconds since the archive's newest bar, or None for unknown."""
        newest = self._latest_bar_time(symbol, resolution)
        if newest is None:
            return None
        return max(0.0, now - newest)

    # ----------------------------------------------------------- serving

    def rows_for(self, symbol, resolution, archive):
        """The series to decide on: `archive` with this cycle's fetch on top.

        Not the fetch alone -- the archive carries the deep history the
        indicators warm up on, and the fetch is a 1000-minute window.
        Not the archive alone -- that is the stale series the guard
        refuses, and the whole point of the fetch.
        """
        fetched = self._fetched.get(symbol, {}).get(resolution)
        if not fetched:
            return list(archive or [])
        return overlay_recent(archive, fetched)
