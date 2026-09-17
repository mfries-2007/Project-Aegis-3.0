"""Candle coverage report: day bucketing, gaps, threshold projection."""

from tools.candle_report import (
    build_report,
    longest_gap_seconds,
    per_day_counts,
    projection,
)


HOUR = 3600
DAY = 86400


def day_of_hours(base_day_start, *hours):
    return [base_day_start + h * HOUR for h in hours]


def test_per_day_counts_buckets_by_local_day():
    base = 12 * DAY  # any day start
    times = day_of_hours(base, 1, 2, 3) + day_of_hours(base + DAY, 5)
    days = per_day_counts(times, 7)
    assert days[0][0] > days[1][0]  # newest first
    counts = {day: count for day, count in days}
    assert sorted(counts.values()) == [1, 3]


def test_per_day_counts_limits_days():
    base = 12 * DAY
    times = [base + d * DAY for d in range(10)]
    days = per_day_counts(times, 3)
    assert len(days) == 3


def test_longest_gap_seconds():
    base = 12 * DAY
    times = [base, base + HOUR, base + 5 * HOUR]
    assert longest_gap_seconds(times) == 4 * HOUR
    assert longest_gap_seconds([]) == 0
    assert longest_gap_seconds([42]) == 0


def test_projection_already_met():
    times = list(range(0, 31_000 * 60, 60))
    result = projection(times, 30_000)
    assert result == {"met": True, "eta_days": None, "rate_per_day": None}


def test_projection_eta_from_trailing_rate():
    import time as time_module

    # 60 full days of coverage ending now -> 1440 candles/day.
    end = int(time_module.time())
    times = list(range(end - 60 * DAY, end, 60))
    result = projection(times, len(times) + 14_400)  # 10 more full days
    assert result["met"] is False
    assert result["eta_days"] == 10.0
    assert result["rate_per_day"] == 1440.0


def test_projection_idle_collection_has_no_eta():
    # All data older than 7 days: rate ~0, eta None.
    old = 100 * DAY
    times = list(range(old - 30 * DAY, old, 60))
    result = projection(times, len(times) + 1_000)
    assert result["met"] is False
    assert result["eta_days"] is None
    assert result["rate_per_day"] < 1


def test_build_report_over_tmp_archive(tmp_path):
    import json
    import time as time_module

    symbol_dir = tmp_path / "BTCUSD"
    symbol_dir.mkdir()
    now = int(time_module.time())
    times = [now - i * 60 for i in range(500)]
    candles = [
        {"time": t, "open": 1, "high": 1, "low": 1, "close": 1, "volume": 0}
        for t in times
    ]
    (symbol_dir / "1m.json").write_text(json.dumps(candles), encoding="utf-8")
    (tmp_path / "EMPTY").mkdir()  # symbol with no archive at all

    report = build_report(
        candles_dir=tmp_path, resolution="1m", days=3, threshold=300
    )

    assert set(report["symbols"]) == {"BTCUSD", "EMPTY"}
    info = report["symbols"]["BTCUSD"]
    assert info["candles"] == 500
    assert info["threshold_met"] is True
    assert info["longest_gap_hours"] == 0.0
    assert report["symbols"]["EMPTY"] == {"candles": 0}
