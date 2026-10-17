"""The guard is not widened; the collection is made to serve it.

WHAT THIS PINS
--------------
`execution/feed_health.py` refuses an entry on a 1m bar older than 300 s,
and that is the right contract for a traded symbol. But the ARCHIVE for
a symbol nothing is continuously scanning advanced only on the hourly
`AEGIS_CandleBackfill` task, so the guard and the collection cadence
disagreed. Measured 2026-10-15 (`docs/P0_RECONCILIATION_2026_10_15.md` §5):

    XRPUSD     114 s   healthy
    DOGEUSD   1613 s   feed_stale   <-- ALLOWLISTED for real orders
    BTCUSD    1670 s   feed_stale
    PAXGUSD   1615 s   feed_stale
    ETHUSD    1671 s   feed_stale
    SOLUSD    1672 s   feed_stale

DOGEUSD was tradeable for about the five minutes after each hourly
backfill and refused for the other fifty-five.

Two ways to make the numbers agree, and the difference is the whole
point: widen the guard to an hour (refused -- it accepts an hour-old
price as the basis for a new live order, the shape of the 2026-10-13
incident) or collect what you trade at the cadence you trade it (this).
The tests below are written so that each refusal is pinned somewhere:

  * `TestTheGuardIsNotWidened` fails if someone "fixes" the mismatch by
    raising the budget.
  * `TestCollectionIsDemandDriven` pins the cost guarantee -- a fresh
    archive must NOT be re-fetched, or the collector becomes a request
    storm against a public rate limit.
  * `TestTheMismatchIsClosed` is the acceptance case: the DOGEUSD row
    from the table above has to come out tradeable, through the real
    `_scan_pair` seam the guard sits in.
  * `TestItStillFailsClosed` is the one that would matter most if the
    fix were wrong: a fetch that fails must leave the refusal intact.
"""

import time

from execution.feed_health import DEFAULT_MAX_STALE_SECONDS, FeedHealth
from market_data import feed_collection as fc
from tools import demo_autopilot as ap

NOW = 1_800_000_000.0


def _bars(newest_time, count=3):
    """`count` ascending 1m bars whose newest opens at `newest_time`."""
    return [
        {"time": int(newest_time) - (count - 1 - i) * 60,
         "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
        for i in range(count)
    ]


def _archive_ages(symbol, now, age_seconds):
    """Every resolution the collector probes, all `age_seconds` old.

    All three, because the collector collects all three: a fake that
    only answers for 1m leaves 5m/15m reading as UNKNOWN, which is
    correctly treated as stale, and the symbol gets fetched anyway.
    """
    return {
        (symbol, resolution): now - age_seconds
        for resolution in fc.DEFAULT_RESOLUTIONS
    }


class _FakeDatabase:
    """The one method the collector reads: the cheap index probe."""

    def __init__(self, newest):
        self._newest = dict(newest)

    def latest_bar_time(self, symbol, resolution):
        return self._newest.get((symbol, resolution))


class _FakeService:
    """Stands in for CandleService: an archive age plus a fetch.

    `calls` is the load-bearing part of this double -- several tests here
    are about NOT fetching.
    """

    def __init__(
        self, newest=None, exchange=None, fail=(), persist_fail=()
    ):
        self.database = _FakeDatabase(newest or {})
        self.exchange = dict(exchange or {})
        self.fail = set(fail)
        # (symbol, resolution) pairs whose WRITE dies after a successful
        # fetch -- the 2026-10-16 PAXGUSD case: the daemon writer lost
        # the SQLite lock, so the archive never advanced.
        self.persist_fail = set(persist_fail)
        self.calls = []

    def history(self, symbol, resolution, start, end):
        self.calls.append((symbol, resolution))
        if (symbol, resolution) in self.fail:
            raise ConnectionError("feed down")
        rows = list(self.exchange.get((symbol, resolution), []))
        # The real service persists on a daemon thread; modelled
        # synchronously here so a healthy fetch lands at once.
        if rows and (symbol, resolution) not in self.persist_fail:
            newest = max(int(row.get("time") or 0) for row in rows)
            previous = self.database._newest.get((symbol, resolution))
            if previous is None or newest > previous:
                self.database._newest[(symbol, resolution)] = newest
        return rows


class _ExplodingAnalysis:
    """Any call raises, so a passing test proves analysis never ran."""

    def __getattr__(self, name):
        def _boom(*args, **kwargs):
            raise AssertionError(f"analysis must not run: .{name} called")

        return _boom


class _StubAnalysis:
    """Enough of AnalysisService for `_scan_pair` to reach a record.

    Deliberately minimal: these tests are about whether the guard lets
    the data through, not about what the engine decides with it.
    """

    def timeframe_summary(self, rows, resolution, symbol):
        return {"resolution": resolution, "symbol": symbol, "rows": len(rows)}

    def analyze(self, candles, **kwargs):
        return {
            "decision": {"action": "HOLD"},
            "automation_payload": {
                "execution_ready": False,
                "side": None,
                "strategy": None,
                "confidence": 0.0,
            },
            "analysis": {},
            "price": 1.0,
        }


def _collector(service, **kwargs):
    return fc.FeedCollector(service=service, **kwargs)


def _run(collector, *, symbols=("DOGEUSD",), archive=None, analysis=None):
    run = ap.AutopilotRun(
        symbols=symbols,
        mode="shadow",
        feed_health=FeedHealth(),
        feed_collector=collector,
    )
    run._balance = lambda: 100.0
    run._analysis = analysis or _StubAnalysis()
    run._archive_candles = lambda symbol, resolution: list(
        (archive or {}).get((symbol, resolution), [])
    )
    return run


# -------------------------------------------------------------------
# The refusal that was refused
# -------------------------------------------------------------------


class TestTheGuardIsNotWidened:
    def test_the_entry_budget_is_still_five_minutes(self):
        """The fix is on the COLLECTION side. If this number moves, the
        mismatch has been 'fixed' by accepting an hour-old price as the
        basis for a live order -- which is the incident, not the fix."""
        assert DEFAULT_MAX_STALE_SECONDS == 300

    def test_a_second_staleness_constant_was_not_introduced(self):
        """The budget lives in the guard and is READ from it. A copy here
        is how the two drift apart the next time one is tuned."""
        assert not hasattr(fc, "MAX_STALE_SECONDS")
        assert not hasattr(fc, "DEFAULT_MAX_STALE_SECONDS")

    def test_no_module_restates_the_budget_a_second_time(self):
        """Anywhere in the source tree, not just this file. A second
        binding of the guard's budget is how the guard and the cadence
        drift apart the next time one is tuned -- and one such binding
        did exist: `_FEED_GUARD_BUDGET_SECONDS = 300.0` on line 78 of
        always_on_scanner, restating DEFAULT_MAX_STALE_SECONDS instead
        of importing it (fixed in the same change as this test)."""
        import re
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        budget = float(DEFAULT_MAX_STALE_SECONDS)
        assignment = re.compile(
            r"^[A-Z_][A-Z0-9_]*(?:STALE|BUDGET)[A-Z0-9_]*"
            r"\s*=\s*(\d+(?:\.\d+)?)\b",
            re.MULTILINE,
        )
        guard = (root / "execution" / "feed_health.py").resolve()
        roots = (
            "app", "backtesting", "config", "core", "decision",
            "exchange", "execution", "learning", "market_data",
            "paper_trading", "reports", "risk", "storage",
            "strategy", "tools",
        )
        offenders = {}
        for name in roots:
            for path in sorted((root / name).rglob("*.py")):
                if (
                    "__pycache__" in path.parts
                    or path.resolve() == guard
                    or not path.is_file()  # *.py-named packages exist
                ):
                    continue
                body = path.read_text(
                    encoding="utf-8", errors="ignore"
                )
                for match in assignment.finditer(body):
                    if float(match.group(1)) == budget:
                        line = body.count("\n", 0, match.start()) + 1
                        offenders[
                            f"{path.relative_to(root)}:{line}"
                        ] = match.group(0).strip()
        assert not offenders, (
            "the entry guard's staleness budget must be READ from "
            "execution/feed_health.py, not restated: " + repr(offenders)
        )

    def test_the_scan_loop_reads_the_budget_from_the_guard(self):
        """The positive half: the scanner must import the guard's
        constant, not merely avoid defining its own copy."""
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        body = (root / "app" / "services" / "always_on_scanner.py").read_text(
            encoding="utf-8"
        )

        assert (
            "from execution.feed_health import DEFAULT_MAX_STALE_SECONDS"
            in body
        )
        assert "max_age_seconds=DEFAULT_MAX_STALE_SECONDS" in body


# -------------------------------------------------------------------
# Collection is demand-driven
# -------------------------------------------------------------------


class TestCollectionIsDemandDriven:
    def test_a_fresh_archive_is_not_fetched(self):
        now = NOW
        service = _FakeService(newest={("XRPUSD", "1m"): now - 60,
                                       ("XRPUSD", "5m"): now - 60,
                                       ("XRPUSD", "15m"): now - 60})
        report = _collector(service).refresh(
            ["XRPUSD"], max_age_seconds=300, at=now
        )

        assert report["XRPUSD"]["state"] == "fresh"
        assert service.calls == []

    def test_the_fetch_starts_at_half_the_budget(self):
        """Half, not all: a series served at 95% of the budget is refused
        by the guard it was fetched to satisfy."""
        now = NOW
        rows = {("DOGEUSD", "1m"): _bars(now - 30)}
        fresh_enough = _FakeService(
            newest=_archive_ages("DOGEUSD", now, 100), exchange=rows
        )
        behind = _FakeService(
            newest=_archive_ages("DOGEUSD", now, 200), exchange=rows
        )

        assert _collector(fresh_enough).refresh(
            ["DOGEUSD"], max_age_seconds=300, at=now
        )["DOGEUSD"]["state"] == "fresh"
        assert _collector(behind).refresh(
            ["DOGEUSD"], max_age_seconds=300, at=now
        )["DOGEUSD"]["state"] == "fetched"

    def test_a_symbol_with_no_rows_is_fetched_not_assumed_fresh(self):
        """Unknown is not fresh -- the same direction `FeedHealth` takes.
        A series we have never seen has to be fetched."""
        now = NOW
        service = _FakeService(
            newest={}, exchange={("DOGEUSD", "1m"): _bars(now - 30)}
        )
        report = _collector(service).refresh(
            ["DOGEUSD"], max_age_seconds=300, at=now
        )

        assert report["DOGEUSD"]["state"] == "fetched"
        assert ("DOGEUSD", "1m") in service.calls

    def test_the_budget_drives_the_cadence(self):
        """The coupling itself: a larger budget means a later fetch. This
        is what makes 'change the budget' and 'change the cadence' the
        same edit instead of two numbers that drift."""
        now = NOW
        age = 400  # inside a 3600 s budget, outside a 300 s one
        for budget, expected in ((300, "fetched"), (3600, "fresh")):
            service = _FakeService(
                newest=_archive_ages("DOGEUSD", now, age),
                exchange={("DOGEUSD", "1m"): _bars(now - 30)},
            )
            state = _collector(service).refresh(
                ["DOGEUSD"], max_age_seconds=budget, at=now
            )["DOGEUSD"]["state"]
            assert state == expected, (budget, expected)

    def test_attempts_are_throttled(self):
        """The attempt stamp is written BEFORE the fetch, so a failing
        request is not re-entered every cycle while it is outstanding."""
        now = NOW
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 3600},
            fail={("DOGEUSD", "1m")},
        )
        collector = _collector(service)

        first = collector.refresh(["DOGEUSD"], max_age_seconds=300, at=now)
        second = collector.refresh(
            ["DOGEUSD"], max_age_seconds=300, at=now + 10
        )
        third = collector.refresh(
            ["DOGEUSD"], max_age_seconds=300, at=now + 60
        )

        assert first["DOGEUSD"]["state"] == "failed"
        assert second["DOGEUSD"]["state"] == "throttled"
        assert service.calls.count(("DOGEUSD", "1m")) == 2, (
            "the throttled cycle must not reach the exchange"
        )
        assert third["DOGEUSD"]["state"] == "failed"

    def test_a_throttled_symbol_does_not_reuse_a_previous_cycles_rows(self):
        """`_fetched` is cleared per refresh. A stale entry surviving into
        a later cycle would serve bars the guard never saw fetch."""
        now = NOW
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 3600},
            exchange={("DOGEUSD", "1m"): _bars(now - 30)},
        )
        collector = _collector(service)
        collector.refresh(["DOGEUSD"], max_age_seconds=300, at=now)
        assert collector.rows_for("DOGEUSD", "1m", [])

        # Next cycle, throttled: nothing was fetched, so nothing is served.
        collector.refresh(["DOGEUSD"], max_age_seconds=300, at=now + 5)

        assert collector.rows_for("DOGEUSD", "1m", []) == []

    def test_a_symbol_that_left_the_roster_stops_being_served(self):
        now = NOW
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 3600},
            exchange={("DOGEUSD", "1m"): _bars(now - 30)},
        )
        collector = _collector(service)
        collector.refresh(["DOGEUSD"], max_age_seconds=300, at=now)
        collector.refresh(["XRPUSD"], max_age_seconds=300, at=now)

        assert collector.rows_for("DOGEUSD", "1m", []) == []

    def test_a_fetch_failure_is_reported_not_raised(self):
        now = NOW
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 3600},
            fail={("DOGEUSD", "1m")},
        )
        report = _collector(service).refresh(
            ["DOGEUSD"], max_age_seconds=300, at=now
        )

        assert report["DOGEUSD"]["state"] == "failed"
        assert "ConnectionError" in report["DOGEUSD"]["errors"]["1m"]

    def test_an_unreadable_archive_probe_is_unknown_not_fresh(self):
        now = NOW

        class _Broken(_FakeService):
            def __init__(self):
                super().__init__()
                self.database = object()  # no latest_bar_time at all

        service = _Broken()
        report = _collector(service).refresh(
            ["DOGEUSD"], max_age_seconds=300, at=now
        )

        assert report["DOGEUSD"]["state"] != "fresh", (
            "an unreadable probe must not read as fresh"
        )
        assert ("DOGEUSD", "1m") in service.calls, (
            "and it must have tried to fetch"
        )


# -------------------------------------------------------------------
# Overlay: history kept, newest bar replaced
# -------------------------------------------------------------------


class TestOverlay:
    def test_fetched_wins_on_a_shared_bar_time(self):
        archive = [{"time": 100, "close": 1.0}, {"time": 160, "close": 2.0}]
        fetched = [{"time": 160, "close": 9.0}, {"time": 220, "close": 3.0}]

        merged = fc.overlay_recent(archive, fetched)

        assert [row["time"] for row in merged] == [100, 160, 220]
        assert [row["close"] for row in merged] == [1.0, 9.0, 3.0]

    def test_an_empty_fetch_is_a_no_op(self):
        archive = [{"time": 100, "close": 1.0}]

        assert fc.overlay_recent(archive, None) == archive
        assert fc.overlay_recent(archive, []) == archive

    def test_the_archive_history_is_not_truncated_to_the_fetch_window(self):
        """The fetch is a 1000-minute window; the indicators warm up on
        the archive. Replacing rather than overlaying would hand them a
        different series than they had before this change."""
        archive = _bars(NOW - 3600, count=5000)
        fetched = _bars(NOW - 30, count=5)

        merged = fc.overlay_recent(archive, fetched)

        assert len(merged) == 5000 + 5
        assert merged[-1]["time"] == int(NOW - 30)


# -------------------------------------------------------------------
# The acceptance case
# -------------------------------------------------------------------


class TestTheMismatchIsClosed:
    def test_an_allowlisted_symbol_is_no_longer_refused_for_the_hour(self):
        """The measured DOGEUSD row from the 2026-10-15 table: 1613 s old
        because the only thing refreshing it ran hourly.

        Asserted from both sides, because only the pair means anything:
        the stale archive ALONE is refused, and the same symbol after
        one cycle of collection is not.
        """
        now = time.time()
        stale_archive = _bars(now - 1613, count=500)
        exchange = {("DOGEUSD", "1m"): _bars(now - 70, count=30)}
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 1613}, exchange=exchange
        )
        run = _run(
            _collector(service),
            archive={("DOGEUSD", "1m"): stale_archive},
        )

        # The refusal the reconciliation recorded, reproduced exactly.
        alone = FeedHealth().check(candles=stale_archive, at=now)
        assert not alone.healthy and alone.reason == "feed_stale"

        report = run._collect_for_decisions()
        record = run._scan_pair("DOGEUSD", "SWING")

        assert report["DOGEUSD"]["state"] == "fetched"
        assert ("DOGEUSD", "1m") in service.calls
        assert record.get("skipped") != "feed_stale"

    def test_the_series_handed_to_the_guard_is_the_fresh_one(self):
        now = time.time()
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 3600},
            exchange={("DOGEUSD", "1m"): _bars(now - 60, count=4)},
        )
        run = _run(
            _collector(service),
            archive={("DOGEUSD", "1m"): _bars(now - 3600, count=4)},
        )
        run._collect_for_decisions()

        candles_1m = run._candles("DOGEUSD", "1m")

        assert FeedHealth().check(candles=candles_1m).healthy, (
            "the guard must be given the fetched bars, not the archive it "
            "was about to refuse"
        )

    def test_a_cycle_collects_before_it_analyses(self):
        """Ordering, not just presence: collection inside the same cycle
        is what makes the guarded entry a verdict on current data."""
        now = time.time()
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 3600},
            exchange={("DOGEUSD", "1m"): _bars(now - 60, count=4)},
        )
        run = _run(
            _collector(service),
            archive={("DOGEUSD", "1m"): _bars(now - 3600, count=4)},
        )

        run.cycle()

        assert ("DOGEUSD", "1m") in service.calls


# -------------------------------------------------------------------
# Fail-closed
# -------------------------------------------------------------------


class TestItStillFailsClosed:
    def test_a_failed_fetch_leaves_the_refusal_intact(self):
        """The one that would matter most if the fix were wrong. A dead
        exchange must not become a tradeable symbol."""
        now = time.time()
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 1613},
            fail={("DOGEUSD", "1m")},
        )
        run = _run(
            _collector(service),
            archive={("DOGEUSD", "1m"): _bars(now - 1613, count=500)},
            analysis=_ExplodingAnalysis(),
        )

        report = run._collect_for_decisions()
        record = run._scan_pair("DOGEUSD", "SWING")

        assert report["DOGEUSD"]["state"] == "failed"
        assert record["skipped"] == "feed_stale"
        assert record["feed"]["reason"] == "feed_stale"

    def test_a_failed_fetch_does_not_break_the_cycle(self):
        """Collection is best-effort by construction: a cycle must still
        complete, so the risk stops and close detection keep running."""
        now = time.time()
        service = _FakeService(
            newest={("DOGEUSD", "1m"): now - 3600},
            fail={("DOGEUSD", "1m")},
        )
        run = _run(_collector(service))

        summary = run.cycle()

        assert "error" not in str(summary.get("halted") or "")

    def test_an_exploding_collector_does_not_stop_the_cycle(self):
        class _ExplodingCollector:
            def refresh(self, *args, **kwargs):
                raise RuntimeError("collector exploded")

            def rows_for(self, symbol, resolution, archive):
                return list(archive or [])

        run = _run(_ExplodingCollector())

        summary = run.cycle()

        assert summary["results"], "the roster was still visited"


# -------------------------------------------------------------------
# Tuning guardrails
# -------------------------------------------------------------------


class TestDefaultsAreDeliberate:
    def test_all_three_resolutions_are_collected(self):
        """A fresh 1m beside a two-hour-old 15m is a regime read from a
        different market; the higher timeframes are what analyze() reads."""
        assert fc.DEFAULT_RESOLUTIONS == ("1m", "5m", "15m")

    def test_the_refresh_margin_leaves_room_inside_the_budget(self):
        assert 0.0 < fc.DEFAULT_REFRESH_AT_FRACTION < 1.0

    def test_the_window_matches_the_scanners(self):
        """Two callers asking for different spans of one series is how
        the summaries they analyse start disagreeing."""
        from app.services import always_on_scanner as scanner

        source = scanner.__file__
        with open(source, encoding="utf-8") as handle:
            body = handle.read()

        assert "1000 * 60" in body
        assert fc.HISTORY_WINDOW_MINUTES == 1000


# -------------------------------------------------------------------
# "fetched" != "archived" (2026-10-16: the PAXGUSD 1m case)
# -------------------------------------------------------------------


class TestTheReportDistinguishesLanding:
    def test_a_fetch_that_landed_says_so(self):
        now = NOW
        service = _FakeService(
            newest=_archive_ages("PAXGUSD", now, 400),
            exchange={("PAXGUSD", "1m"): _bars(now - 30, count=5)},
        )

        row = _collector(service).refresh(
            ["PAXGUSD"], max_age_seconds=300, at=now
        )["PAXGUSD"]

        assert row["state"] == "fetched"
        assert row["archived"]["1m"] is True

    def test_a_999_row_fetch_that_never_landed_is_not_just_fetched(self):
        """The live measurement: 999 rows `fetched`, writer dead on
        `database is locked`, archive still 3716 s old."""
        now = NOW
        service = _FakeService(
            newest=_archive_ages("PAXGUSD", now, 3716),
            exchange={("PAXGUSD", "1m"): _bars(now - 30, count=999)},
            persist_fail={("PAXGUSD", "1m")},
        )

        row = _collector(service, landing_wait_seconds=0.0).refresh(
            ["PAXGUSD"], max_age_seconds=300, at=now
        )["PAXGUSD"]

        assert row["state"] == "fetched"
        assert row["fetched"]["1m"] == 999
        assert row["archived"]["1m"] is False, (
            "rows returned by a dead writer must not read as archived"
        )
        assert row["ages"]["1m"] == 3716, (
            "and the report must still show how old the archive is"
        )

    def test_a_not_landed_fetch_is_announced_where_the_operator_reads(
        self, capsys
    ):
        now = time.time()
        service = _FakeService(
            newest=_archive_ages("PAXGUSD", now, 3716),
            exchange={("PAXGUSD", "1m"): _bars(now - 30, count=999)},
            persist_fail={("PAXGUSD", "1m")},
        )
        run = _run(
            _collector(service, landing_wait_seconds=0.0),
            symbols=("PAXGUSD",),
        )

        run._collect_for_decisions()
        out = capsys.readouterr().out

        assert "fetched but NOT archived" in out
        assert "PAXGUSD:1m" in out

    def test_a_landed_fetch_is_not_announced_as_lost(self, capsys):
        now = time.time()
        service = _FakeService(
            newest=_archive_ages("PAXGUSD", now, 400),
            exchange={("PAXGUSD", "1m"): _bars(now - 30)},
        )
        run = _run(_collector(service), symbols=("PAXGUSD",))

        run._collect_for_decisions()
        out = capsys.readouterr().out

        assert "NOT archived" not in out
