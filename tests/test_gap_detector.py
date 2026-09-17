"""Tests for market_data.gap_detector."""

from __future__ import annotations

import json

from market_data.gap_detector import (
    GapRecord,
    GapReport,
    detect_gaps_in_candles,
    scan_directory,
)


def _make_candle(time: int) -> dict:
    return {"time": time, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1.0}


class TestDetectGapsInCandles:
    def test_no_gaps_continuous_1m(self):
        candles = [_make_candle(t) for t in range(1000, 1060 * 5, 60)]
        gaps = detect_gaps_in_candles(candles, "BTCUSD", "1m")
        assert gaps == []

    def test_single_gap_detected(self):
        # 3 continuous 1m candles, then a 3-minute gap, then 1 more
        times = [1000, 1060, 1120, 1300]  # gap between 1120 and 1300 = 180s > 90s threshold
        candles = [_make_candle(t) for t in times]
        gaps = detect_gaps_in_candles(candles, "BTCUSD", "1m")
        assert len(gaps) == 1
        assert gaps[0].gap_start == 1120
        assert gaps[0].gap_end == 1300
        assert gaps[0].missing_candles == 2  # 180/60 - 1

    def test_duplicate_timestamp_flagged(self):
        candles = [_make_candle(1000), _make_candle(1000)]
        gaps = detect_gaps_in_candles(candles, "BTCUSD", "1m")
        assert len(gaps) == 1
        assert gaps[0].actual_interval == 0
        assert gaps[0].missing_candles == 0

    def test_unknown_resolution_returns_empty(self):
        candles = [_make_candle(1000), _make_candle(2000)]
        gaps = detect_gaps_in_candles(candles, "BTCUSD", "2h")
        assert gaps == []

    def test_single_candle_returns_empty(self):
        gaps = detect_gaps_in_candles([_make_candle(1000)], "BTCUSD", "1m")
        assert gaps == []

    def test_empty_list_returns_empty(self):
        gaps = detect_gaps_in_candles([], "BTCUSD", "1m")
        assert gaps == []

    def test_tolerance_factor_respected(self):
        # 5m resolution = 300s expected. With tolerance 1.5, threshold = 450s.
        # Gap of 400s should NOT be flagged; gap of 600s SHOULD be flagged.
        candles = [
            _make_candle(0),
            _make_candle(400),   # 400s < 450s threshold, no gap
            _make_candle(1000),  # 600s > 450s threshold, gap
        ]
        gaps = detect_gaps_in_candles(candles, "BTCUSD", "5m", tolerance_factor=1.5)
        assert len(gaps) == 1
        assert gaps[0].gap_start == 400
        assert gaps[0].gap_end == 1000

    def test_missing_candles_without_time_key_skipped(self):
        candles = [{"open": 100}, _make_candle(1060)]
        gaps = detect_gaps_in_candles(candles, "BTCUSD", "1m")
        assert gaps == []


class TestScanDirectory:
    def test_scan_valid_directory(self, tmp_path):
        candles_dir = tmp_path / "candles" / "BTCUSD"
        candles_dir.mkdir(parents=True)

        data = [_make_candle(t) for t in range(0, 600, 60)]  # 10 continuous 1m candles
        with open(candles_dir / "1m.json", "w") as f:
            json.dump(data, f)

        report = scan_directory(tmp_path)
        assert report.total_files_scanned == 1
        assert report.total_candles_examined == 10
        assert report.is_clean

    def test_scan_detects_gap_in_file(self, tmp_path):
        candles_dir = tmp_path / "candles" / "ETHUSD"
        candles_dir.mkdir(parents=True)

        # 3 candles with a gap
        data = [_make_candle(0), _make_candle(60), _make_candle(300)]
        with open(candles_dir / "1m.json", "w") as f:
            json.dump(data, f)

        report = scan_directory(tmp_path)
        assert report.total_gaps_found == 1
        assert report.gaps[0].symbol == "ETHUSD"
        assert not report.is_clean

    def test_scan_handles_invalid_json(self, tmp_path):
        candles_dir = tmp_path / "candles" / "BTCUSD"
        candles_dir.mkdir(parents=True)

        with open(candles_dir / "1m.json", "w") as f:
            f.write("not valid json{{{")

        report = scan_directory(tmp_path)
        assert len(report.errors) == 1
        assert report.total_files_scanned == 1

    def test_scan_missing_candles_directory(self, tmp_path):
        report = scan_directory(tmp_path)
        assert len(report.errors) == 1
        assert "not found" in report.errors[0]

    def test_scan_filters_by_symbol(self, tmp_path):
        for sym in ["BTCUSD", "ETHUSD"]:
            d = tmp_path / "candles" / sym
            d.mkdir(parents=True)
            with open(d / "1m.json", "w") as f:
                json.dump([_make_candle(0)], f)

        report = scan_directory(tmp_path, symbols=["BTCUSD"])
        assert report.total_files_scanned == 1

    def test_scan_filters_by_resolution(self, tmp_path):
        d = tmp_path / "candles" / "BTCUSD"
        d.mkdir(parents=True)
        for res in ["1m", "5m"]:
            with open(d / f"{res}.json", "w") as f:
                json.dump([_make_candle(0)], f)

        report = scan_directory(tmp_path, resolutions=["5m"])
        assert report.total_files_scanned == 1

    def test_scan_sorts_out_of_order_candles(self, tmp_path):
        d = tmp_path / "candles" / "BTCUSD"
        d.mkdir(parents=True)

        # Out of order but continuous when sorted
        data = [_make_candle(120), _make_candle(0), _make_candle(60)]
        with open(d / "1m.json", "w") as f:
            json.dump(data, f)

        report = scan_directory(tmp_path)
        assert report.is_clean


class TestGapReport:
    def test_summary_format(self):
        report = GapReport(
            total_files_scanned=2,
            total_candles_examined=100,
            total_gaps_found=1,
            total_missing_candles=5,
        )
        text = report.summary()
        assert "Files scanned: 2" in text
        assert "Candles examined: 100" in text
        assert "Gaps found: 1" in text
        assert "Total missing candles: 5" in text

    def test_is_clean_when_no_issues(self):
        assert GapReport().is_clean is True

    def test_not_clean_with_gaps(self):
        report = GapReport(gaps=[GapRecord("X", "1m", 0, 100, 60, 100, 1)])
        assert report.is_clean is False

    def test_not_clean_with_errors(self):
        report = GapReport(errors=["bad file"])
        assert report.is_clean is False