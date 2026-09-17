"""Tests for backtesting.walk_forward."""

from __future__ import annotations

import pytest

from backtesting.walk_forward import (
    WalkForwardReport,
    WindowResult,
    generate_windows,
    validate_minimum_samples,
)


class TestGenerateWindows:
    def test_basic_anchored_walk_forward(self):
        # 100 candles, train=40, test=20, step=20
        windows = generate_windows(100, 40, 20, 20)
        assert len(windows) == 3
        # First window
        assert windows[0] == (0, 40, 40, 60)
        # Second window advances by step_size
        assert windows[1] == (20, 60, 60, 80)
        # Third window
        assert windows[2] == (40, 80, 80, 100)

    def test_default_step_equals_test_size(self):
        windows = generate_windows(100, 50, 25)
        assert windows[0] == (0, 50, 50, 75)
        assert windows[1] == (25, 75, 75, 100)
        assert len(windows) == 2

    def test_insufficient_data_returns_empty(self):
        windows = generate_windows(10, 8, 5)
        assert windows == []

    def test_single_window_exact_fit(self):
        windows = generate_windows(60, 40, 20)
        assert len(windows) == 1
        assert windows[0] == (0, 40, 40, 60)

    def test_invalid_sizes_raise(self):
        with pytest.raises(ValueError):
            generate_windows(100, 0, 20)
        with pytest.raises(ValueError):
            generate_windows(100, 40, -1)
        with pytest.raises(ValueError):
            generate_windows(100, 40, 20, 0)


class TestWalkForwardReport:
    def _make_report_with_strategies(self):
        w1 = WindowResult(
            window_index=0, train_start=0, train_end=50,
            test_start=50, test_end=70, train_candles=50, test_candles=20,
            strategies={
                "BOS": {"total_trades": 10, "wins": 7, "net_pnl": 50.0},
                "CHoCH": {"total_trades": 5, "wins": 2, "net_pnl": -10.0},
            },
        )
        w2 = WindowResult(
            window_index=1, train_start=20, train_end=70,
            test_start=70, test_end=90, train_candles=50, test_candles=20,
            strategies={
                "BOS": {"total_trades": 8, "wins": 6, "net_pnl": 30.0},
                "CHoCH": {"total_trades": 6, "wins": 4, "net_pnl": 20.0},
            },
        )
        return WalkForwardReport(
            symbol="BTCUSD", mode="ANALYSIS", total_candles=100,
            train_size=50, test_size=20, step_size=20,
            windows=[w1, w2],
        )

    def test_num_windows(self):
        report = self._make_report_with_strategies()
        assert report.num_windows == 2

    def test_strategy_win_rates(self):
        report = self._make_report_with_strategies()
        rates = report.strategy_win_rates()
        assert "BOS" in rates
        assert len(rates["BOS"]) == 2
        assert rates["BOS"][0] == pytest.approx(0.7)
        assert rates["BOS"][1] == pytest.approx(0.75)

    def test_strategy_stability_bos_is_stable(self):
        report = self._make_report_with_strategies()
        stability = report.strategy_stability()
        # BOS: mean=0.725, std~0.025, CV~0.034
        assert stability["BOS"] < 0.5

    def test_summary_contains_strategy_names(self):
        report = self._make_report_with_strategies()
        text = report.summary()
        assert "BOS" in text
        assert "CHoCH" in text
        assert "BTCUSD" in text

    def test_empty_report(self):
        report = WalkForwardReport(
            symbol="ETHUSD", mode="PAPER", total_candles=10,
            train_size=5, test_size=3, step_size=3,
        )
        assert report.num_windows == 0
        assert report.strategy_win_rates() == {}
        assert report.strategy_stability() == {}


class TestValidateMinimumSamples:
    def test_passes_with_sufficient_profitable_windows(self):
        w1 = WindowResult(
            window_index=0, train_start=0, train_end=50,
            test_start=50, test_end=70, train_candles=50, test_candles=20,
            strategies={"S1": {"total_trades": 35, "wins": 20, "net_pnl": 100.0}},
        )
        w2 = WindowResult(
            window_index=1, train_start=20, train_end=70,
            test_start=70, test_end=90, train_candles=50, test_candles=20,
            strategies={"S1": {"total_trades": 40, "wins": 25, "net_pnl": 80.0}},
        )
        report = WalkForwardReport(
            symbol="BTCUSD", mode="ANALYSIS", total_candles=100,
            train_size=50, test_size=20, step_size=20, windows=[w1, w2],
        )
        result = validate_minimum_samples(report, min_trades_per_window=30)
        assert result["S1"] is True

    def test_fails_when_not_enough_trades(self):
        w1 = WindowResult(
            window_index=0, train_start=0, train_end=50,
            test_start=50, test_end=70, train_candles=50, test_candles=20,
            strategies={"S1": {"total_trades": 5, "wins": 3, "net_pnl": 10.0}},
        )
        report = WalkForwardReport(
            symbol="BTCUSD", mode="ANALYSIS", total_candles=100,
            train_size=50, test_size=20, step_size=20, windows=[w1],
        )
        result = validate_minimum_samples(report, min_trades_per_window=30)
        assert result["S1"] is False

    def test_fails_when_unprofitable(self):
        w1 = WindowResult(
            window_index=0, train_start=0, train_end=50,
            test_start=50, test_end=70, train_candles=50, test_candles=20,
            strategies={"S1": {"total_trades": 35, "wins": 10, "net_pnl": -50.0}},
        )
        w2 = WindowResult(
            window_index=1, train_start=20, train_end=70,
            test_start=70, test_end=90, train_candles=50, test_candles=20,
            strategies={"S1": {"total_trades": 35, "wins": 12, "net_pnl": -30.0}},
        )
        report = WalkForwardReport(
            symbol="BTCUSD", mode="ANALYSIS", total_candles=100,
            train_size=50, test_size=20, step_size=20, windows=[w1, w2],
        )
        result = validate_minimum_samples(report, min_trades_per_window=30)
        assert result["S1"] is False