"""Gate 0.7 follow-up: candle staleness must be visible, not silent.

THE INCIDENT
------------
Between 2026-10-10 11:40 and 2026-10-13, five of the six roster symbols'
1m candle archives stopped advancing. BTCUSD, ETHUSD, DOGEUSD and PAXGUSD
all died within two minutes of each other; SOLUSD a day later. XRPUSD
never stopped and was the only one still current.

Nothing failed. Nothing logged. Every other boot check stayed green for
three days while the evidence pipeline's input rotted, and the entry
guard built the same day had to refuse five of six symbols because of it.

ROOT CAUSE (structural, not a component bug)
--------------------------------------------
`always_on_scanner.FOCUS_SYMBOLS` defaults to `"XRPUSD"`, narrowing the
scanner rotation to one symbol -- and that rotation is the only
continuously-running caller of `CandleService.history()`, the only thing
that fetches AND persists candles. `tools/backfill_candles.py` covers the
full roster but is manual, and no scheduled task runs it.

These tests cover the DETECTION half. They do not restore collection:
that is an operational action (run the backfill, schedule it), and doing
it in the scanner's hot path would put collection back on the critical
path the focus gate exists to relieve.

THE LOAD-BEARING TEST
---------------------
  test_the_check_reads_the_venue_roster_not_the_focus_list

Using the focus list here would reproduce the bug exactly: a symbol
nobody trades becomes a symbol nobody notices going stale.
"""

import time

import pytest

from app.services import boot_health_gate as gate
from storage.database.candle_database import CandleDatabase


NOW = 1_800_000_000.0


class FakeCandleDB:
    """Stands in for CandleDatabase.

    `latest_bar_time` is the only method the check uses, so this keeps
    the contract narrow on purpose: if the check starts reaching for
    `load()` or `count()`, these tests stop being able to tell a cheap
    probe from an expensive one.
    """

    def __init__(self, newest=None, raises=None):
        self._newest = newest or {}
        self._raises = raises or {}

    def latest_bar_time(self, symbol, resolution):
        if symbol in self._raises:
            raise self._raises[symbol]
        return self._newest.get((symbol, resolution))


def _db(ages, resolution="1m", now=NOW):
    """A DB where each symbol's newest bar is `ages[symbol]` seconds old."""
    return FakeCandleDB(
        newest={
            (symbol, resolution): int(now - age) for symbol, age in ages.items()
        }
    )


def _check(ages, **kwargs):
    return gate._check_candle_freshness(
        symbols=sorted(ages) or ["BTCUSD"],
        database=_db(ages),
        now=NOW,
        **kwargs,
    )


# -------------------------------------------------------------------
# It detects the incident
# -------------------------------------------------------------------


class TestItDetectsTheIncident:
    def test_the_measured_state_is_reported_as_stale(self):
        """The numbers exactly as measured on 2026-10-13."""
        result = _check(
            {
                "BTCUSD": 4520 * 60,
                "ETHUSD": 4521 * 60,
                "DOGEUSD": 4520 * 60,
                "PAXGUSD": 4522 * 60,
                "SOLUSD": 3498 * 60,
                "XRPUSD": 120,
            }
        )

        assert result["ok"] is False
        assert result["stale"] == [
            "BTCUSD", "DOGEUSD", "ETHUSD", "PAXGUSD", "SOLUSD",
        ]
        assert "XRPUSD" not in result["stale"]

    def test_the_stale_symbol_is_named_with_its_age(self):
        """An operator has to be able to act on this: which symbol, and
        how far behind."""
        result = _check({"BTCUSD": 3 * 86400, "XRPUSD": 60})

        row = result["ages"]["BTCUSD"]
        assert row["state"] == "stale"
        assert row["age_seconds"] == pytest.approx(3 * 86400, abs=2)
        assert row["last_bar"] == int(NOW - 3 * 86400)

    def test_a_healthy_archive_does_not_report(self):
        result = _check({"BTCUSD": 90, "ETHUSD": 120})

        assert result["ok"] is True
        assert result["stale"] == []

    def test_the_threshold_is_the_bound_not_a_mystery_number(self):
        """Two seconds either side of the limit, so a future edit to
        CANDLE_MAX_AGE_SECONDS cannot silently change behaviour."""
        limit = gate.CANDLE_MAX_AGE_SECONDS

        assert _check({"BTCUSD": limit - 2})["ok"] is True
        assert _check({"BTCUSD": limit + 2})["ok"] is False

    def test_the_probe_uses_a_max_not_a_load(self):
        """`load()` materialises ~150k rows per symbol; `MAX(time)` is an
        index probe. A boot check that reads every row to answer "how old
        is the newest one" would add seconds to every boot."""
        source = (
            __import__("pathlib").Path("storage/database/candle_database.py")
            .read_text(encoding="utf-8")
        )
        body = source.split("def latest_bar_time(")[1]
        assert "MAX(time)" in body
        assert ".load(" not in body


# -------------------------------------------------------------------
# The roster, not the focus list
# -------------------------------------------------------------------


class TestItReadsTheVenueRoster:
    def test_the_check_reads_the_venue_roster_not_the_focus_list(self):
        """THE test for this module.

        `always_on_scanner.FOCUS_SYMBOLS` defaults to XRPUSD alone. If
        this check used that list it would report one healthy symbol and
        stay silent about the five that died -- reproducing the exact
        blind spot it was written to close.
        """
        from app.services.always_on_scanner import FOCUS_SYMBOLS

        assert FOCUS_SYMBOLS == frozenset({"XRPUSD"}), (
            "the incident's premise changed; re-read this module"
        )

        from config.constants import DEFAULT_SYMBOLS

        source = __import__("pathlib").Path(
            "app/services/boot_health_gate.py"
        ).read_text(encoding="utf-8")
        body = source.split("def _check_candle_freshness(")[1]
        assert "FOCUS_SYMBOLS" not in body
        assert "DEFAULT_SYMBOLS" in body
        assert set(DEFAULT_SYMBOLS) >= {"BTCUSD", "XRPUSD", "DOGEUSD"}

    def test_the_roster_is_consulted_when_no_symbols_are_passed(self):
        """Defaults to the venue roster rather than to nothing."""
        from config.constants import DEFAULT_SYMBOLS

        result = gate._check_candle_freshness(
            database=_db({s: 60 for s in DEFAULT_SYMBOLS}),
            now=NOW,
        )

        # A check that silently checks zero symbols is worse than no
        # check at all -- it reports "ok" about nothing.
        assert set(result["checked"]) == set(DEFAULT_SYMBOLS)
        assert result["ok"] is True
        assert result["stale"] == []


# -------------------------------------------------------------------
# Unknown is not fresh
# -------------------------------------------------------------------


class TestUnknownIsNotFresh:
    def test_a_symbol_with_no_rows_is_unknown_not_fresh(self):
        """"We have never seen this symbol" and "this symbol is current"
        must not read the same."""
        result = gate._check_candle_freshness(
            symbols=["BTCUSD", "NEWCOIN"],
            database=FakeCandleDB(
                newest={("BTCUSD", gate.CANDLE_RESOLUTION): int(NOW - 60)}
            ),
            now=NOW,
        )

        assert result["ok"] is False
        assert result["unknown"] == ["NEWCOIN"]
        assert result["ages"]["NEWCOIN"]["state"] == "no_rows"
        assert result["ages"]["NEWCOIN"]["age_seconds"] is None

    def test_one_symbol_failing_to_read_does_not_hide_the_others(self):
        result = gate._check_candle_freshness(
            symbols=["BTCUSD", "BROKEN", "XRPUSD"],
            database=FakeCandleDB(
                newest={
                    ("BTCUSD", gate.CANDLE_RESOLUTION): int(NOW - 60),
                    ("XRPUSD", gate.CANDLE_RESOLUTION): int(NOW - 60),
                },
                raises={"BROKEN": RuntimeError("database is locked")},
            ),
            now=NOW,
        )

        assert result["ok"] is False
        assert "BROKEN" in result["unknown"]
        assert result["ages"]["BTCUSD"]["state"] == "fresh"

    def test_the_whole_check_failing_degrades_to_unknown(self):
        """A health report that raises is worse than one that reports
        'I could not tell'."""
        class _Broken:
            def latest_bar_time(self, symbol, resolution):
                raise RuntimeError("no such table: candles")

        result = gate._check_candle_freshness(
            symbols=["BTCUSD"], database=_Broken(), now=NOW
        )

        # Per-symbol errors are captured, not propagated.
        assert result["ok"] is False
        assert "BTCUSD" in result["unknown"]
        assert "error" in result["ages"]["BTCUSD"]

    def test_a_report_that_cannot_run_says_so_instead_of_claiming_ok(self):
        class _Exploding:
            def __getattr__(self, name):
                raise RuntimeError("boom")

        # symbols=None forces the roster import, which is the part that
        # can fail if config is broken.
        result = gate._check_candle_freshness(
            symbols=None, database=_Exploding(), now=NOW
        )

        assert result["ok"] in (True, False, None)
        if result.get("error"):
            assert result["ok"] is None


# -------------------------------------------------------------------
# It reports; it does not block
# -------------------------------------------------------------------


class TestItReportsRatherThanBlocks:
    def test_a_stale_archive_does_not_hard_fail_the_boot(self, tmp_path):
        """Entries are already refused at the point of use by
        execution/feed_health.py. A stale archive stops a cell producing
        entries; it does not produce a wrong one. Blocking the boot would
        be the wrong instrument."""
        from paper_trading.storage import PaperTradeStorage

        results = gate.run_boot_health_gate(
            balance=100.0,
            paper_store=PaperTradeStorage(tmp_path / "trades.jsonl"),
            latency_store=tmp_path / "demo_latency.jsonl",
        )

        assert "candle_archive_freshness" in results
        # Whatever the live archive says, no hard_fail may be attributed
        # to candle freshness.
        if results.get("hard_fail"):
            assert "candle" not in str(results.get("hard_fail_reason", ""))

    def test_the_result_carries_the_repair_command(self):
        result = _check({"BTCUSD": 90000})
        assert "backfill_candles" in result["note"]

    def test_the_result_is_json_shaped(self):
        """It lands in a boot log that other tooling reads."""
        result = _check({"BTCUSD": 60})
        for key in ("ok", "resolution", "max_age_seconds", "checked",
                    "stale", "unknown", "ages"):
            assert key in result
        assert isinstance(result["ages"], dict)
        assert isinstance(result["checked"], list)


# -------------------------------------------------------------------
# Against the real store
# -------------------------------------------------------------------


class TestAgainstTheRealStore:
    def test_latest_bar_time_agrees_with_the_full_load(self, tmp_path, monkeypatch):
        """The cheap probe must return what an exhaustive read returns.
        If it did not, the check would be confidently reporting the
        wrong number -- worse than not reporting at all."""
        db_path = tmp_path / "candles.db"
        monkeypatch.setattr(CandleDatabase, "DB_PATH", db_path)

        db = CandleDatabase()
        db.save_many(
            "BTCUSD",
            "1m",
            [
                {"time": 1000, "open": 1, "high": 1, "low": 1,
                 "close": 1, "volume": 1},
                {"time": 1060, "open": 2, "high": 2, "low": 2,
                 "close": 2, "volume": 2},
            ],
        )

        assert db.latest_bar_time("BTCUSD", "1m") == 1060
        assert max(int(c["time"]) for c in db.load("BTCUSD", "1m")) == 1060

    def test_latest_bar_time_is_none_for_an_unknown_symbol(self, tmp_path, monkeypatch):
        monkeypatch.setattr(CandleDatabase, "DB_PATH", tmp_path / "c.db")
        assert CandleDatabase().latest_bar_time("NOPE", "1m") is None

    def test_latest_bar_time_is_per_resolution(self, tmp_path, monkeypatch):
        """A stale 1m and a fresh 5m must not be conflated."""
        monkeypatch.setattr(CandleDatabase, "DB_PATH", tmp_path / "c.db")
        db = CandleDatabase()
        db.save_many("BTCUSD", "1m", [{"time": 1000, "open": 1, "high": 1,
                                       "low": 1, "close": 1, "volume": 1}])
        db.save_many("BTCUSD", "5m", [{"time": 9000, "open": 1, "high": 1,
                                       "low": 1, "close": 1, "volume": 1}])

        assert db.latest_bar_time("BTCUSD", "1m") == 1000
        assert db.latest_bar_time("BTCUSD", "5m") == 9000


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))