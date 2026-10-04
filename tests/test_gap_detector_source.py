"""Gap detector must measure the candles the ENGINE reads.

`market_data/gap_detector.py` was the last reader in the tree pointed at
`data/candles/*.json` instead of SQLite. That backup is stale for
BTCUSD (measured 2026-10-04: 3,155 rows in JSON against 138,883 in
SQLite at 1m), so a gap report built from it described a series that is
in fact complete.

These tests pin the SOURCE, not just the output: a detector that
returns plausible gaps from the wrong store is worse than one that
fails loudly.
"""

import json

import pytest

from market_data.gap_detector import scan_directory


def _candles(n, start=1_700_000_000, step=60):
    return [
        {"time": start + i * step, "open": 1.0, "high": 1.1,
         "low": 0.9, "close": 1.0}
        for i in range(n)
    ]


class FakeDatabase:
    """Stands in for CandleDatabase."""

    def __init__(self, rows_by_key, fail=False):
        self.rows = rows_by_key
        self.fail = fail
        self.calls = []

    def load(self, symbol, resolution, start=None, end=None):
        self.calls.append((symbol, resolution))
        if self.fail:
            raise RuntimeError("database is locked")
        return list(self.rows.get((symbol, resolution), []))


@pytest.fixture
def tree(tmp_path):
    """A candles/ tree whose JSON is deliberately SHORTER than SQLite."""
    root = tmp_path / "candles" / "BTCUSD"
    root.mkdir(parents=True)
    json_rows = _candles(50)
    (root / "1m.json").write_text(json.dumps(json_rows), encoding="utf-8")
    return tmp_path, json_rows


class TestReadsSqlite:
    def test_report_measures_sqlite_not_the_json_backup(self, tree):
        tmp_path, json_rows = tree
        db = FakeDatabase({("BTCUSD", "1m"): _candles(5000)})

        report = scan_directory(tmp_path, database=db)

        assert db.calls == [("BTCUSD", "1m")], "SQLite was not consulted"
        assert report.total_candles_examined == 5000, (
            "the report was built from the stale JSON backup "
            f"({len(json_rows)} rows) instead of SQLite (5000 rows)"
        )

    def test_a_gap_the_json_hides_is_found(self, tree):
        """The whole point: the backup's 50 bars look continuous."""
        tmp_path, _ = tree
        # 5000 bars with a hole in the middle -- invisible in 50.
        rows = _candles(5000)
        db = FakeDatabase({("BTCUSD", "1m"): rows})
        holed = rows[:100] + [
            dict(r, time=r["time"] + 3600) for r in rows[100:]
        ]
        db.rows[("BTCUSD", "1m")] = holed

        report = scan_directory(tmp_path, database=db)
        assert report.total_gaps_found > 0, (
            "a discontinuity present only in the real archive was missed"
        )

    def test_disagreement_is_reported_not_silently_resolved(self, tree):
        tmp_path, _ = tree
        db = FakeDatabase({("BTCUSD", "1m"): _candles(5000)})

        report = scan_directory(tmp_path, database=db)

        assert any("stale" in message for message in report.errors), (
            "a stale JSON backup must be reported, not silently ignored"
        )

    def test_matching_stores_report_no_disagreement(self, tmp_path):
        root = tmp_path / "candles" / "ETHUSD"
        root.mkdir(parents=True)
        rows = _candles(100)
        (root / "1m.json").write_text(json.dumps(rows), encoding="utf-8")
        db = FakeDatabase({("ETHUSD", "1m"): rows})

        report = scan_directory(tmp_path, database=db)

        assert not any("stale" in m for m in report.errors)
        assert report.total_candles_examined == 100


class TestFallsBackToJson:
    def test_json_is_used_when_no_database_is_supplied(self, tree):
        tmp_path, json_rows = tree
        report = scan_directory(tmp_path, database=None)
        assert report.total_candles_examined == len(json_rows)

    def test_json_is_used_when_sqlite_raises(self, tree):
        """The archive exists for exactly this case."""
        tmp_path, json_rows = tree
        db = FakeDatabase({}, fail=True)

        report = scan_directory(tmp_path, database=db)

        assert report.total_candles_examined == len(json_rows)
        assert any("SQLite read failed" in m for m in report.errors)


class TestUnaffectedBehaviour:
    def test_missing_directory_is_an_error_not_a_crash(self, tmp_path):
        report = scan_directory(tmp_path / "nope", database=None)
        assert report.errors

    def test_empty_database_does_not_silently_hide_the_backup(self, tree):
        """An empty SQLite read is data, not a reason to skip the file."""
        tmp_path, json_rows = tree
        db = FakeDatabase({("BTCUSD", "1m"): []})
        report = scan_directory(tmp_path, database=db)
        assert report.total_candles_examined == 0
        assert any("stale" in m for m in report.errors)
