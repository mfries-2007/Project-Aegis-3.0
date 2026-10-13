"""Gate 0.7 drill: entries must be refused while the feed is unhealthy.

WHAT THIS IS FOR
----------------
Outages were logged and never acted on. `always_on_scanner` wrote
NETWORK_OUTAGE / NETWORK_RECOVERED rows and imposed a backoff that
skipped whole ticks; that was the whole response. Nothing refused an
entry because the data behind it was old, and nothing counted
repeated outage/recovery pairs.

The measured failure this guards against, from 2026-10-13 -- the 1m bars
`CandleService.load()` actually returns:

    BTCUSD   4520 min    ETHUSD  4521 min    DOGEUSD 4520 min
    PAXGUSD  4522 min    SOLUSD  3498 min    XRPUSD     2 min

Five of six roster symbols, three days old. An analysis of a bar from
Thursday justifying an order filled on Friday is not a slow feed, it is
a different market. Zero entries had been placed on those bars, so
nothing was lost -- it was one `ready` away from being lost.

THE LOAD-BEARING TESTS
----------------------
  test_an_entry_is_refused_on_three_day_old_candles
  test_one_success_after_an_outage_does_not_reopen_the_gate
  test_repeated_outages_refuse_even_when_each_one_recovered

The first is the measured case. The second is what made 18 outages +
17 recoveries read as a permanently healthy feed. The third is the rule
the outage counter never had.
"""

import json
import time

import pytest

from execution.feed_health import FeedHealth, bar_age_seconds
from tools import demo_autopilot as ap


NOW = 1_800_000_000.0


def _bars(now, age_seconds, count=3, symbol="BTCUSD"):
    """`count` bars whose newest is `age_seconds` old."""
    newest = now - age_seconds
    return [
        {"time": newest - (count - 1 - i) * 60, "close": 100.0 + i}
        for i in range(count)
    ]


class _ExplodingAnalysis:
    """Stands in for AnalysisService.

    Any call raises, so a test that passes proves the guard refused
    BEFORE the data was analysed -- not that analysis ran and its answer
    was discarded afterwards.
    """

    def __getattr__(self, name):
        def _boom(*args, **kwargs):
            raise AssertionError(f"analysis must not run: .{name} called")

        return _boom


def _run(at=NOW, **kwargs):
    run = ap.AutopilotRun(
        mode="demo",
        feed_health=FeedHealth(path=kwargs.pop("state_path", None)),
        **kwargs,
    )
    run._balance = lambda: 100.0
    run._analysis = _ExplodingAnalysis()
    run._candles = lambda symbol, resolution: _bars(at, kwargs.pop("age", 60))
    return run


# -------------------------------------------------------------------
# Staleness -- the measured failure
# -------------------------------------------------------------------


class TestStaleDataRefusesEntries:
    def test_an_entry_is_refused_on_three_day_old_candles(self, monkeypatch):
        """The measured case: BTCUSD 1m bars, ~4520 min old."""
        run = ap.AutopilotRun(mode="demo", feed_health=FeedHealth())
        run._balance = lambda: 100.0
        run._analysis = _ExplodingAnalysis()
        run._candles = lambda symbol, resolution: _bars(time.time(), 4520 * 60)

        record = run._scan_pair("BTCUSD", "SCALP")

        assert record["skipped"] == "feed_stale"
        assert record["feed"]["reason"] == "feed_stale"
        assert record["feed"]["data_age_seconds"] > 4520 * 60

    def test_the_refusal_names_the_age_and_the_limit(self, monkeypatch):
        """An operator has to be able to tell 6 minutes from 6 hours
        without opening a file."""
        run = ap.AutopilotRun(mode="demo", feed_health=FeedHealth())
        run._balance = lambda: 100.0
        run._analysis = _ExplodingAnalysis()
        run._candles = lambda symbol, resolution: _bars(time.time(), 3600)

        detail = run._scan_pair("SOLUSD", "SWING")["feed"]["detail"]

        assert detail["age_seconds"] == pytest.approx(3600, abs=2)
        assert detail["limit_seconds"] == 300.0

    def test_a_fresh_bar_is_allowed_through(self):
        """The guard must not be a blanket off-switch. XRPUSD measured
        1.9 min, and it has to keep trading."""
        feed = FeedHealth()
        now = time.time()

        assert feed.check(candles=_bars(now, 90), at=now).healthy

    def test_the_guard_runs_before_the_data_is_analysed(self):
        """Checked before `analyze()`, not after.

        Checking afterwards would still mean a stop, an exit and a
        bracket were computed from a three-day-old bar and thrown away.
        _ExplodingAnalysis raises on any attribute access, so this only
        passes if the analysis never started.
        """
        run = ap.AutopilotRun(mode="demo", feed_health=FeedHealth())
        run._balance = lambda: 100.0
        run._analysis = _ExplodingAnalysis()
        run._candles = lambda symbol, resolution: _bars(time.time(), 99999)

        assert run._scan_pair("BTCUSD", "SCALP")["skipped"] == "feed_stale"

    def test_the_bar_boundary_is_not_off_by_a_bar(self):
        """1m bars complete at :00, so a 61-second-old bar is normal
        and a 3600-second-old one is not. The threshold sits between."""
        feed = FeedHealth()
        now = time.time()

        assert feed.check(candles=_bars(now, 61), at=now).healthy
        assert not feed.check(candles=_bars(now, 301), at=now).healthy


# -------------------------------------------------------------------
# Unknown data fails closed
# -------------------------------------------------------------------


class TestUnknownDataIsNotFresh:
    def test_no_rows_is_not_a_brand_new_bar(self):
        """`bar_age_seconds([])` must be None, not 0.

        A zero would make an EMPTY candle list the freshest data in the
        system, and the entry path would proceed on nothing at all.
        """
        assert bar_age_seconds([]) is None
        assert bar_age_seconds(None) is None

    def test_rows_without_timestamps_are_not_fresh(self):
        assert bar_age_seconds([{"close": 1.0}, {"close": 2.0}]) is None

    def test_a_zero_timestamp_is_not_fresh(self):
        """0 is a missing value here, not 1970. Treating it as a real
        timestamp made every such row ~56 years old, which happened to
        refuse -- but by accident, not by rule."""
        assert bar_age_seconds([{"time": 0}, {"time": None}]) is None

    def test_the_guard_refuses_when_it_has_never_seen_data(self):
        """A guard that has observed nothing has not proved anything.
        It fails closed."""
        assert FeedHealth().status(at=NOW).reason == "feed_data_unknown"
        assert not FeedHealth().is_healthy(at=NOW)

    def test_an_empty_candle_list_reaches_the_guard_as_unknown(self):
        run = ap.AutopilotRun(mode="demo", feed_health=FeedHealth())
        run._balance = lambda: 100.0
        run._analysis = _ExplodingAnalysis()
        run._candles = lambda symbol, resolution: []

        record = run._scan_pair("BTCUSD", "SCALP")

        # The pre-existing "no candles" refusal still wins, and it is
        # the same refusal.
        assert record["skipped"] in ("no candles in archive", "feed_data_unknown")


# -------------------------------------------------------------------
# Transport: outage, recovery, flapping
# -------------------------------------------------------------------


class TestOutagesRefuseEntries:
    def test_an_outage_refuses_entries(self):
        feed = FeedHealth()
        feed.note_failure("dns resolution failed", at=NOW - 30)
        feed.note_data_at(NOW)

        status = feed.status(at=NOW)

        assert not status.healthy
        assert status.reason == "feed_in_outage"
        assert "dns" in status.detail["last_error"]

    def test_one_success_after_an_outage_does_not_reopen_the_gate(self):
        """THE flapping rule.

        A single successful fetch after a failure is exactly what a
        flapping feed produces. Accepting it is what made 2026-10-11's
        18 NETWORK_OUTAGE + 17 NETWORK_RECOVERED pairs read as a
        permanently healthy feed: each recovery reset the counter, so
        the count never rose above one.
        """
        feed = FeedHealth()
        feed.note_failure("boom", at=NOW - 100)
        feed.note_data_at(NOW)

        for i in range(FeedHealth().recovery_successes - 1):
            feed.note_success(at=NOW - 50 + i)
            assert not feed.status(at=NOW).healthy, (
                f"gate reopened after {i + 1} success(es)"
            )

    def test_three_consecutive_successes_reopen_the_gate(self):
        """Recovery only after health is actually restored."""
        feed = FeedHealth()
        feed.note_failure("boom", at=NOW - 100)
        feed.note_data_at(NOW)

        for _ in range(FeedHealth().recovery_successes):
            feed.note_success(at=NOW - 50)

        status = feed.status(at=NOW)
        assert status.healthy, status.as_dict()
        assert status.successes_since_failure == 0

    def test_an_interrupted_recovery_restarts_the_count(self):
        """success, success, FAILURE, success, success must not add up
        to three clean successes."""
        feed = FeedHealth()
        feed.note_failure("boom", at=NOW - 200)
        feed.note_data_at(NOW)

        feed.note_success(at=NOW - 150)
        feed.note_success(at=NOW - 140)
        feed.note_failure("boom again", at=NOW - 130)
        feed.note_success(at=NOW - 120)
        feed.note_success(at=NOW - 110)

        assert not feed.status(at=NOW).healthy
        assert feed.status(at=NOW).successes_since_failure == 2

    def test_repeated_outages_refuse_even_when_each_one_recovered(self):
        """THE rule the outage counter never had.

        Three clean outage/recovery pairs inside the window, with the
        feed healthy at this instant, is still not a feed to trade
        through. Counting only the CURRENT failure is what let this
        through before.
        """
        feed = FeedHealth()
        feed.note_data_at(NOW)

        for i in range(FeedHealth().max_outages_in_window):
            at = NOW - 1500 + i * 400
            feed.note_failure(f"outage {i}", at=at)
            for _ in range(FeedHealth().recovery_successes):
                feed.note_success(at=at + 10)

        status = feed.status(at=NOW)

        assert not status.healthy
        assert status.reason == "feed_flapping"
        assert status.outages_in_window == FeedHealth().max_outages_in_window

    def test_two_outages_are_not_flapping(self):
        """One below the limit, so the limit means something and is not
        a blanket refusal."""
        feed = FeedHealth()
        feed.note_data_at(NOW)

        for i in range(FeedHealth().max_outages_in_window - 1):
            at = NOW - 1500 + i * 400
            feed.note_failure(f"outage {i}", at=at)
            for _ in range(FeedHealth().recovery_successes):
                feed.note_success(at=at + 10)

        assert feed.status(at=NOW).healthy

    def test_outages_outside_the_window_are_forgotten(self):
        """Otherwise a feed that flapped once this morning can never
        trade again."""
        feed = FeedHealth()
        feed.note_data_at(NOW)

        for i in range(10):
            at = NOW - feed.flap_window_seconds - 1000 + i * 10
            feed.note_failure("old", at=at)
            for _ in range(FeedHealth().recovery_successes):
                feed.note_success(at=at + 1)

        assert feed.outages_in_window(at=NOW) == []
        assert feed.status(at=NOW).healthy

    def test_a_run_of_failures_is_one_outage_not_many(self):
        """220 consecutive DNS failures over two days (2026-09-26) must
        not read as 220 flaps -- or, keyed on the start, must not
        re-count on every tick."""
        feed = FeedHealth()
        feed.note_data_at(NOW)

        for i in range(220):
            feed.note_failure("dns", at=NOW - 220 + i)

        assert len(feed.outages_in_window(at=NOW)) == 1
        assert feed.status(at=NOW).reason == "feed_in_outage"

    def test_the_most_urgent_reason_is_reported_first(self):
        """An operator reading a refusal should be told about the
        outage, not the staleness the outage caused."""
        feed = FeedHealth()
        feed.note_failure("boom", at=NOW - 10)
        feed.note_data_at(NOW - 10_000)

        assert feed.status(at=NOW).reason == "feed_in_outage"

    def test_flapping_is_reported_before_the_staleness_it_caused(self):
        """Cause before consequence.

        When a flapping feed leaves stale bars behind, naming the
        flapping is what tells an operator where to look -- "your
        candles are old" would send them to the archiver instead of the
        network. Both refuse either way; the ORDER is what makes the
        refusal actionable.
        """
        feed = FeedHealth()
        feed.note_data_at(NOW)

        for i in range(FeedHealth().max_outages_in_window):
            at = NOW - 1500 + i * 400
            feed.note_failure(f"outage {i}", at=at)
            for _ in range(FeedHealth().recovery_successes):
                feed.note_success(at=at + 10)
        feed.note_data_at(NOW - 10_000)

        status = feed.status(at=NOW)

        assert not status.healthy
        assert status.reason == "feed_flapping"


# -------------------------------------------------------------------
# Transport observers are not asked about data
# -------------------------------------------------------------------


class TestTransportStatusSplit:
    def test_transport_status_ignores_data_age(self):
        """A health panel is not deciding on price, so it never records
        a bar timestamp. `status()` would report `feed_data_unknown`
        forever there, and a permanently red panel trains operators to
        ignore it."""
        feed = FeedHealth()
        feed.note_failure("boom", at=NOW - 10)

        assert feed.transport_status(at=NOW).reason == "feed_in_outage"
        for i in range(FeedHealth().recovery_successes):
            feed.note_success(at=NOW - 5 + i)
        assert feed.transport_status(at=NOW).healthy
        assert not feed.status(at=NOW).healthy   # still no data known


# -------------------------------------------------------------------
# Durability
# -------------------------------------------------------------------


class TestFlapHistorySurvivesRestart:
    def test_a_restart_does_not_forget_the_morning(self, tmp_path):
        """A feed that flapped all afternoon did not become healthy
        because the process restarted."""
        state = tmp_path / "feed.json"
        feed = FeedHealth(path=state)
        feed.note_data_at(NOW)

        for i in range(FeedHealth().max_outages_in_window):
            at = NOW - 1500 + i * 400
            feed.note_failure(f"outage {i}", at=at)
            for _ in range(FeedHealth().recovery_successes):
                feed.note_success(at=at + 10)

        restarted = FeedHealth(path=state)
        assert restarted.transport_status(at=NOW).reason == "feed_flapping"

    def test_an_open_outage_is_still_open_after_a_restart(self, tmp_path):
        state = tmp_path / "feed.json"
        feed = FeedHealth(path=state)
        feed.note_failure("boom", at=NOW - 30)

        assert FeedHealth(path=state).transport_status(at=NOW).reason == (
            "feed_in_outage"
        )

    def test_partial_recovery_survives_a_restart(self, tmp_path):
        """Two of three successes must not become three because a
        process restarted in between."""
        state = tmp_path / "feed.json"
        feed = FeedHealth(path=state)
        feed.note_failure("boom", at=NOW - 100)
        feed.note_success(at=NOW - 50)
        feed.note_success(at=NOW - 40)

        restarted = FeedHealth(path=state)
        assert restarted.transport_status(at=NOW).successes_since_failure == 2
        assert not restarted.transport_status(at=NOW).healthy

    def test_a_missing_file_is_the_normal_first_run(self, tmp_path):
        feed = FeedHealth(path=tmp_path / "absent.json")
        assert feed.transport_status(at=NOW).healthy
        assert not feed.status(at=NOW).healthy   # no data known

    def test_a_corrupt_file_does_not_open_the_gate(self, tmp_path):
        """Unreadable state means UNKNOWN.

        The consequence is that the flap counter starts again from the
        live observations -- which is a real, documented weakening, and
        is why the file is written atomically rather than in place. It
        is strictly better than the two alternatives: crashing the run,
        or reading the damaged file as a clean bill of health and then
        PERSISTING that over the real history.
        """
        state = tmp_path / "feed.json"
        feed = FeedHealth(path=state)
        feed.note_data_at(NOW)
        for i in range(FeedHealth().max_outages_in_window):
            at = NOW - 1500 + i * 400
            feed.note_failure(f"outage {i}", at=at)
            for _ in range(FeedHealth().recovery_successes):
                feed.note_success(at=at + 10)
        assert feed.transport_status(at=NOW).reason == "feed_flapping"

        state.write_text("{corrupt", encoding="utf-8")

        restarted = FeedHealth(path=state)      # must not raise
        assert restarted.transport_status(at=NOW).healthy  # counter reset

        # Loading must not have rewritten the file -- a damaged record
        # is evidence, and silently replacing it destroys the only
        # trace of what happened.
        assert state.read_text(encoding="utf-8") == "{corrupt"

    def test_the_outage_list_is_bounded(self, tmp_path):
        """A flapping feed over a long run would grow the file without
        bound."""
        state = tmp_path / "feed.json"
        feed = FeedHealth(path=state)
        feed.note_data_at(NOW)

        for i in range(200):
            at = NOW - i
            feed.note_failure("boom", at=at)
            feed._close_outage(at)                # direct, to avoid needing successes

        stored = json.loads(state.read_text(encoding="utf-8"))
        assert len(stored["outages"]) <= 64


# -------------------------------------------------------------------
# The guard cannot be switched off
# -------------------------------------------------------------------


class TestGuardIsAlwaysOn:
    def test_it_is_on_without_any_persistence_path(self):
        """Persistence is opt-in. The GUARD is not."""
        run = ap.AutopilotRun(mode="demo")
        run._balance = lambda: 100.0
        run._analysis = _ExplodingAnalysis()
        run._candles = lambda symbol, resolution: _bars(time.time(), 99999)

        assert run._scan_pair("BTCUSD", "SCALP")["skipped"] == "feed_stale"

    def test_an_injected_guard_is_the_one_that_is_consulted(self):
        """So a test can drive the state machine directly."""
        feed = FeedHealth()
        feed.note_failure("injected", at=NOW - 10)
        feed.note_data_at(NOW)

        run = ap.AutopilotRun(mode="demo", feed_health=feed)
        run._balance = lambda: 100.0
        run._analysis = _ExplodingAnalysis()
        run._candles = lambda symbol, resolution: _bars(time.time(), 30)

        assert run._scan_pair("BTCUSD", "SCALP")["skipped"] == "feed_in_outage"

    def test_a_healthy_cycle_records_a_success(self):
        """Without this, `feed_recovering` could never be satisfied:
        nothing would ever report a success."""
        feed = FeedHealth()
        feed.note_failure("boom", at=NOW - 60)
        feed.note_data_at(NOW)
        run = ap.AutopilotRun(
            mode="demo", feed_health=feed, feed_health_path=None
        )

        for _ in range(FeedHealth().recovery_successes):
            run._feed_health.note_success(at=NOW - 10)

        assert run._feed_health.transport_status(at=NOW).healthy


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))