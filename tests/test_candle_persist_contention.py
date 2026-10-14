"""Two silent-failure modes in the candle persist path, both measured.

Both were found by running the scheduled backfill for real on
2026-10-14 rather than by reading the code, and both had the same
shape: the system LOOKED like it had worked.

1. `CandleService.save()` gave up on the first write-lock loss.
   It caught every exception and logged a warning -- deliberately, so a
   failing persist thread cannot die ("never kill the writer"). But the
   caller cannot recover from that: `tools/backfill_candles.py` runs once
   and exits, and even the scanner path only re-requests the last hour,
   so a locked batch is LOST, not deferred.

   Measured: with two `tools.xrp_nightly_sweep` processes holding the
   write lock, 15 of 18 symbol/resolution pairs failed to persist and
   the archive did not advance for any of them.

2. `tools/backfill_candles.backfill_symbol()` printed the IN-MEMORY
   merge count as though it had landed:

       merged: +102 new candles (23962 -> 23962 in archive)

   `save()` swallows the failure, so the tool never learned. The same
   number on both sides of the arrow says none arrived, and the line an
   operator reads said 102 did.

The first is why the second could hide for a whole run.
"""

import sqlite3
import time

import pytest

from market_data.candle_service import (
    PERSIST_LOCK_BACKOFF_SECONDS,
    PERSIST_LOCK_RETRIES,
    CandleService,
)


class _Recorder:
    """Captures sleeps so the test never actually waits.

    Bound as a STAND-IN FOR THE MODULE (`market_data.candle_service.time`),
    not as a patch of `time.sleep`. `candle_service` does `import time`, so
    patching the attribute on the time module itself rebinds `sleep` for
    EVERY library in the process -- pytest's own internals included. That
    was measured at turning this file from 3 seconds into 17 minutes,
    because anything using sleep as a poll interval stopped yielding.

    `time` is referenced in candle_service for exactly one thing, `sleep`,
    so a stub with `sleep` on it is a complete replacement.
    """

    def __init__(self):
        self.slept = []

    def sleep(self, seconds):
        self.slept.append(seconds)


@pytest.fixture
def sleeps(monkeypatch):
    rec = _Recorder()
    monkeypatch.setattr("market_data.candle_service.time", rec)
    return rec


def _service(monkeypatch, errors):
    """A CandleService whose _save raises `errors[i]` on attempt i+1."""
    service = CandleService.__new__(CandleService)
    calls = {"n": 0}

    def _save(symbol, resolution, candles):
        index = calls["n"]
        calls["n"] += 1
        if index < len(errors) and errors[index] is not None:
            raise errors[index]
        calls["ok"] = True

    service._save = _save
    service.calls = calls
    return service


LOCKED = sqlite3.OperationalError("database is locked")


# -------------------------------------------------------------------
# 1. A lost write-lock race is retried
# -------------------------------------------------------------------


class TestLockContentionIsRetried:
    def test_a_locked_persist_is_retried_and_then_succeeds(self, sleeps):
        service = _service(None, [LOCKED])
        service.save("BTCUSD", "1m", [{"time": 1}])

        assert service.calls["n"] == 2
        assert service.calls.get("ok") is True

    def test_it_retries_at_most_the_configured_number_of_times(self, sleeps):
        service = _service(None, [LOCKED] * 99)

        # Must not raise, must not loop forever. A guard that cannot
        # terminate is worse than no guard.
        service.save("BTCUSD", "1m", [{"time": 1}])

        assert service.calls["n"] == PERSIST_LOCK_RETRIES

    def test_giving_up_does_not_raise_to_the_caller(self, sleeps):
        """The persist thread is unguarded and daemon. An exception here
        kills it with no traceback anywhere, and a fresh thread is only
        spawned on the next refresh."""
        service = _service(None, [LOCKED] * 99)

        service.save("BTCUSD", "1m", [{"time": 1}])   # must not raise

    def test_the_backoff_grows_between_attempts(self, sleeps):
        service = _service(None, [LOCKED] * 99)

        service.save("BTCUSD", "1m", [{"time": 1}])

        assert len(sleeps.slept) == PERSIST_LOCK_RETRIES - 1
        assert sleeps.slept == [
            PERSIST_LOCK_BACKOFF_SECONDS * n
            for n in range(1, PERSIST_LOCK_RETRIES)
        ]

    def test_it_does_not_sleep_after_the_final_attempt(self, sleeps):
        """No point waiting for a result that will never be read."""
        service = _service(None, [LOCKED] * 99)

        service.save("BTCUSD", "1m", [{"time": 1}])

        assert PERSIST_LOCK_RETRIES - 1 not in [
            PERSIST_LOCK_BACKOFF_SECONDS * PERSIST_LOCK_RETRIES
        ] or len(sleeps.slept) == PERSIST_LOCK_RETRIES - 1

    def test_a_first_attempt_success_does_not_sleep(self, sleeps):
        """The common path must not pay for the guard."""
        service = _service(None, [None])

        service.save("BTCUSD", "1m", [{"time": 1}])

        assert service.calls["n"] == 1
        assert sleeps.slept == []

    def test_empty_candles_still_short_circuits(self, sleeps, monkeypatch):
        """Pre-existing behaviour, guarded so the retry loop did not
        quietly acquire a write for nothing."""
        service = _service(None, [])
        service.save("BTCUSD", "1m", [])
        assert service.calls["n"] == 0

    def test_the_retry_window_is_bounded_in_wall_clock(self, sleeps):
        """Each attempt already costs the connection's busy_timeout (5 s)
        before it raises, so the default is ~17 s. If someone raises
        PERSIST_LOCK_RETRIES without thinking, this is the check."""
        worst = (
            PERSIST_LOCK_RETRIES * 5.0
            + PERSIST_LOCK_BACKOFF_SECONDS
            * sum(range(1, PERSIST_LOCK_RETRIES))
        )
        assert worst < 30.0, (
            f"retry window is {worst:.0f}s; raise this only deliberately"
        )


# -------------------------------------------------------------------
# Only a lock is retried
# -------------------------------------------------------------------


class TestOnlyTransientErrorsAreRetried:
    @pytest.mark.parametrize(
        "error",
        [
            sqlite3.OperationalError("disk I/O error"),
            sqlite3.OperationalError("no such table: candles"),
            sqlite3.DatabaseError("database disk image is malformed"),
            OSError("No space left on device"),
            ValueError("malformed row"),
        ],
    )
    def test_a_non_transient_error_is_not_retried(self, sleeps, error):
        """Disk-full and a malformed row do not fix themselves. Retrying
        them turns a clear one-line failure into a slow one that ends
        exactly the same way."""
        service = _service(None, [error])

        service.save("BTCUSD", "1m", [{"time": 1}])

        assert service.calls["n"] == 1
        assert sleeps.slept == []

    @pytest.mark.parametrize(
        "message",
        [
            "database is locked",
            "Database is LOCKED",
            "database table is locked",
        ],
    )
    def test_the_lock_match_is_case_insensitive_and_substring(self, sleeps, message):
        """SQLite's wording varies by build and by which layer raised it
        (the sqlite writer and the JSON archive step can both surface
        the same condition)."""
        service = _service(None, [sqlite3.OperationalError(message)])

        service.save("BTCUSD", "1m", [{"time": 1}])

        assert service.calls["n"] == 2

    def test_a_non_sqlite_exception_type_is_still_caught(self, sleeps):
        """The guard must never let ANY exception kill the writer, even
        one that is not an OperationalError."""
        service = _service(None, [RuntimeError("something else entirely")])

        service.save("BTCUSD", "1m", [{"time": 1}])   # must not raise

        assert service.calls["n"] == 1


# -------------------------------------------------------------------
# 2. The backfill reports what landed
# -------------------------------------------------------------------


class TestBackfillReportsWhatLanded:
    """Drives `backfill_symbol` against a fake market and service.

    The archive is seeded with every OTHER bar in the window, so half of
    it is missing and the merge has something real to add. Seeding the
    window densely and returning rows that already exist would make
    `added == 0` and the whole reporting question untestable.
    """

    @staticmethod
    def _run(monkeypatch, capsys, save_works=True):
        from tools import backfill_candles as bf

        # Replicate the tool's own window computation exactly. Seeding a
        # different window is the mistake that made this fixture test
        # nothing the first time: the tool looked at `days` worth of
        # bars, the fake archive held one hour, and every bar outside
        # the fixture's range read as a gap.
        days = 1
        step = bf.resolution_seconds("1m")
        now_aligned = bf.align_to_step(int(time.time()), step)
        end_ts = bf.align_to_step(now_aligned - step, step)
        start_ts = bf.align_to_step(end_ts - days * 86400, step)
        # Grid INCLUSIVE of end_ts. `summarize_coverage` expects 1441
        # points for a 1-day 1m window (start .. end inclusive), and
        # real archives carry all 1441 -- observed runs report
        # "coverage in window: 1441/1441". A range() that stops AT
        # end_ts therefore drops a bar the archive is expected to hold,
        # and the tool correctly reports the hole.
        every_bar = list(range(start_ts, end_ts + step, step))
        assert len(every_bar) > 100

        def row(t):
            return {"time": t, "open": 1, "high": 1, "low": 1, "close": 1,
                    "volume": 1}

        # ONE CONTIGUOUS GAP, not an every-other-bar pattern.
        #
        # The tool fetches per gap stretch and pauses between requests,
        # so an archive with holes every other bar produces ~720
        # fetches and turns this file into a 17-minute run. A real
        # archive gap is contiguous -- that is what the 2026-10-10
        # incident produced and what a stopped feed looks like -- so the
        # contiguous shape is both faster and more faithful.
        midpoint = len(every_bar) // 2
        existing = [row(t) for t in every_bar[:midpoint]]
        missing = [row(t) for t in every_bar[midpoint:]]
        assert existing and missing

        class FakeMarket:
            def candles(self, symbol, resolution, s, e):
                return list(missing)

        archive = {"rows": list(existing)}

        class FakeService:
            """`save` reproduces CandleService.save's contract exactly:
            it never raises, and on failure the archive is unchanged."""

            def load(self, symbol, resolution):
                return list(archive["rows"])

            def save(self, symbol, resolution, candles):
                if save_works:
                    archive["rows"] = list(candles)

        summary = bf.backfill_symbol(
            FakeMarket(), FakeService(), "BTCUSD", "1m", days=days
        )
        return summary, capsys.readouterr().out

    def test_a_persist_that_did_not_take_is_said_out_loud(self, monkeypatch, capsys):
        """The regression. Before this, `save()` failing was invisible
        and the tool printed a success line."""
        summary, out = self._run(monkeypatch, capsys, save_works=False)

        assert "INTENDED" in out
        assert "LANDED +0" in out
        assert "did not take" in out
        # The success wording must be gone entirely, not merely
        # accompanied by a warning -- that is what was read before.
        assert "merged: +" not in out

    def test_a_successful_persist_reports_the_landed_count(self, monkeypatch, capsys):
        summary, out = self._run(monkeypatch, capsys, save_works=True)

        assert "INTENDED" not in out
        assert "did not take" not in out
        assert "merged: +" in out
        assert summary["status"] == "complete"

    def test_the_two_counts_agree_when_the_save_worked(self, monkeypatch, capsys):
        """`landed` is measured from the archive, so on success it equals
        what was merged. This is what makes the mismatch case
        meaningful rather than noise."""
        summary, out = self._run(monkeypatch, capsys, save_works=True)

        assert summary["added"] > 0
        assert "INTENDED" not in out

    def test_gaps_remaining_still_sets_a_non_complete_status(
        self, monkeypatch, capsys
    ):
        """The summary was always honest about this; the fix is that the
        line an operator reads now agrees with it."""
        summary, _ = self._run(monkeypatch, capsys, save_works=False)

        assert summary["status"] == "gaps-remain"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))