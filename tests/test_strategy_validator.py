"""Tests for backtesting.strategy_validator module (Phase 6)."""

import pytest

from backtesting.strategy_validator import (
    SetupMetrics,
    ValidationThresholds,
    ValidationResult,
    compute_fees,
    compute_metrics,
    compute_slippage,
    generate_validation_report,
    group_and_validate,
    split_out_of_sample,
    validate_setup,
    validate_with_oos,
)


def _make_trade(
    pnl: float = 100.0,
    symbol: str = "BTCUSD",
    strategy: str = "scalp",
    status: str = "CLOSED",
    entry: float = 50000.0,
    sl: float = 49000.0,
    tp: float = 52000.0,
    qty: float = 1.0,
    regime: str = "trending",
    session: str = "london",
    timeframe: str = "5m",
    closed_at: str = "2025-01-01T12:00:00",
) -> dict:
    return {
        "realized_pnl": pnl,
        "symbol": symbol,
        "strategy": strategy,
        "status": status,
        "entry_price": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "quantity": qty,
        "timeframe": timeframe,
        "closed_at": closed_at,
        "metadata": {"regime": regime, "session": session},
    }


class TestComputeFeesAndSlippage:
    def test_compute_fees_round_trip(self):
        assert compute_fees(10000.0, 0.0005) == 10.0

    def test_compute_slippage_round_trip(self):
        assert compute_slippage(10000.0, 0.0002) == 4.0

    def test_zero_notional(self):
        assert compute_fees(0.0, 0.001) == 0.0
        assert compute_slippage(0.0, 0.001) == 0.0


class TestValidationThresholds:
    def test_defaults(self):
        t = ValidationThresholds()
        assert t.minimum_trades == 30
        assert t.target_win_rate == 80.0
        assert t.fee_rate == 0.0005
        assert t.slippage_rate == 0.0002

    def test_custom(self):
        t = ValidationThresholds(minimum_trades=10, target_win_rate=60.0)
        assert t.minimum_trades == 10
        assert t.target_win_rate == 60.0


class TestSetupMetrics:
    def test_to_dict_keys(self):
        m = SetupMetrics(group_key="test")
        d = m.to_dict()
        assert "group_key" in d
        assert "trades" in d
        assert "win_rate" in d
        assert "expectancy" in d
        assert "max_consecutive_losses" in d
        assert "total_fees" in d
        assert "total_slippage" in d


class TestComputeMetrics:
    def test_empty_trades(self):
        t = ValidationThresholds()
        m = compute_metrics([], t)
        assert m.trades == 0
        assert m.win_rate == 0.0

    def test_all_wins(self):
        trades = [_make_trade(pnl=100.0, closed_at=f"2025-01-0{i+1}") for i in range(5)]
        for tr in trades:
            tr["_group_key"] = "test"
        t = ValidationThresholds(fee_rate=0.0, slippage_rate=0.0)
        m = compute_metrics(trades, t)
        assert m.trades == 5
        assert m.wins == 5
        assert m.losses == 0
        assert m.win_rate == 100.0
        assert m.net_pnl == 500.0
        assert m.max_consecutive_losses == 0

    def test_all_losses(self):
        trades = [_make_trade(pnl=-50.0, closed_at=f"2025-01-0{i+1}") for i in range(3)]
        for tr in trades:
            tr["_group_key"] = "test"
        t = ValidationThresholds(fee_rate=0.0, slippage_rate=0.0)
        m = compute_metrics(trades, t)
        assert m.trades == 3
        assert m.wins == 0
        assert m.losses == 3
        assert m.win_rate == 0.0
        assert m.max_consecutive_losses == 3

    def test_mixed_pnl_with_fees(self):
        trades = [
            _make_trade(pnl=200.0, entry=10000.0, qty=1.0, closed_at="2025-01-01"),
            _make_trade(pnl=-100.0, entry=10000.0, qty=1.0, closed_at="2025-01-02"),
        ]
        for tr in trades:
            tr["_group_key"] = "test"
        t = ValidationThresholds(fee_rate=0.001, slippage_rate=0.0)
        m = compute_metrics(trades, t)
        # fees = 10000 * 0.001 * 2 = 20 per trade, total 40
        assert m.total_fees == 40.0
        # net = 200 - 20 + (-100) - 20 = 60
        assert m.net_pnl == 60.0

    def test_equity_curve_length(self):
        trades = [_make_trade(pnl=10.0, closed_at=f"2025-01-0{i+1}") for i in range(4)]
        for tr in trades:
            tr["_group_key"] = "test"
        t = ValidationThresholds(fee_rate=0.0, slippage_rate=0.0)
        m = compute_metrics(trades, t)
        assert len(m.equity_curve) == 5  # initial 0 + 4 trades

    def test_max_drawdown(self):
        trades = [
            _make_trade(pnl=100.0, closed_at="2025-01-01"),
            _make_trade(pnl=-150.0, closed_at="2025-01-02"),
            _make_trade(pnl=50.0, closed_at="2025-01-03"),
        ]
        for tr in trades:
            tr["_group_key"] = "test"
        t = ValidationThresholds(fee_rate=0.0, slippage_rate=0.0)
        m = compute_metrics(trades, t)
        # equity: 0 -> 100 -> -50 -> 0, peak=100, max_dd=150
        assert m.max_drawdown == 150.0

    def test_planned_vs_achieved_rr(self):
        trades = [
            _make_trade(pnl=200.0, entry=100.0, sl=90.0, tp=120.0, qty=1.0, closed_at="2025-01-01"),
        ]
        for tr in trades:
            tr["_group_key"] = "test"
        t = ValidationThresholds(fee_rate=0.0, slippage_rate=0.0)
        m = compute_metrics(trades, t)
        # planned_rr = (120-100)/(100-90) = 2.0
        assert m.avg_planned_rr == 2.0
        # achieved_rr = 200 / (|100-90|*1) = 20.0
        assert m.avg_achieved_rr == 20.0


class TestValidateSetup:
    def test_validated_true(self):
        trades = [_make_trade(pnl=100.0, closed_at=f"2025-01-{i+1:02d}") for i in range(35)]
        for tr in trades:
            tr["_group_key"] = "g"
        t = ValidationThresholds(
            minimum_trades=30,
            target_win_rate=50.0,
            minimum_expectancy=0.0,
            minimum_profit_factor=1.0,
            max_consecutive_losses=10,
            fee_rate=0.0,
            slippage_rate=0.0,
        )
        r = validate_setup(trades, t)
        assert r.validated is True
        assert r.meets_sample is True
        assert r.meets_win_rate is True

    def test_not_enough_trades(self):
        trades = [_make_trade(pnl=100.0, closed_at=f"2025-01-0{i+1}") for i in range(5)]
        for tr in trades:
            tr["_group_key"] = "g"
        t = ValidationThresholds(minimum_trades=30, fee_rate=0.0, slippage_rate=0.0)
        r = validate_setup(trades, t)
        assert r.meets_sample is False
        assert r.validated is False

    def test_consecutive_loss_failure(self):
        trades = [_make_trade(pnl=-10.0, closed_at=f"2025-01-{i+1:02d}") for i in range(35)]
        for tr in trades:
            tr["_group_key"] = "g"
        t = ValidationThresholds(
            minimum_trades=30,
            max_consecutive_losses=5,
            target_win_rate=0.0,
            minimum_expectancy=-999.0,
            minimum_profit_factor=0.0,
            fee_rate=0.0,
            slippage_rate=0.0,
        )
        r = validate_setup(trades, t)
        assert r.meets_consecutive_loss is False
        assert r.validated is False

    def test_to_dict(self):
        trades = [_make_trade(pnl=50.0, closed_at="2025-01-01")]
        for tr in trades:
            tr["_group_key"] = "g"
        r = validate_setup(trades, ValidationThresholds(fee_rate=0.0, slippage_rate=0.0))
        d = r.to_dict()
        assert "validated" in d
        assert "metrics" in d
        assert "meets_sample" in d


class TestGroupAndValidate:
    def test_filters_open_trades(self):
        trades = [
            _make_trade(pnl=100.0, status="CLOSED"),
            _make_trade(pnl=50.0, status="OPEN"),
        ]
        results = group_and_validate(trades, group_by=("strategy",))
        total = sum(r.metrics.trades for r in results.values())
        assert total == 1

    def test_groups_by_symbol(self):
        trades = [
            _make_trade(pnl=100.0, symbol="BTCUSD", closed_at="2025-01-01"),
            _make_trade(pnl=50.0, symbol="ETHUSD", closed_at="2025-01-01"),
        ]
        t = ValidationThresholds(fee_rate=0.0, slippage_rate=0.0)
        results = group_and_validate(trades, group_by=("symbol",), thresholds=t)
        assert len(results) == 2

    def test_groups_by_composite_key(self):
        trades = [
            _make_trade(pnl=100.0, strategy="scalp", symbol="BTCUSD", regime="trending", closed_at="2025-01-01"),
            _make_trade(pnl=50.0, strategy="scalp", symbol="BTCUSD", regime="ranging", closed_at="2025-01-01"),
        ]
        t = ValidationThresholds(fee_rate=0.0, slippage_rate=0.0)
        results = group_and_validate(trades, group_by=("strategy", "symbol", "regime"), thresholds=t)
        assert len(results) == 2

    def test_empty_input(self):
        results = group_and_validate([])
        assert results == {}


class TestSplitOutOfSample:
    def test_default_ratio(self):
        trades = [_make_trade(closed_at=f"2025-01-{i+1:02d}") for i in range(10)]
        in_s, oos = split_out_of_sample(trades, 0.7)
        assert len(in_s) == 7
        assert len(oos) == 3

    def test_preserves_chronological_order(self):
        trades = [
            _make_trade(closed_at="2025-01-03"),
            _make_trade(closed_at="2025-01-01"),
            _make_trade(closed_at="2025-01-02"),
        ]
        in_s, oos = split_out_of_sample(trades, 0.7)
        dates = [t["closed_at"] for t in in_s + oos]
        assert dates == sorted(dates)

    def test_minimum_one_in_sample(self):
        trades = [_make_trade(closed_at="2025-01-01")]
        in_s, oos = split_out_of_sample(trades, 0.7)
        assert len(in_s) >= 1


class TestValidateWithOos:
    def test_returns_both_results(self):
        trades = [_make_trade(pnl=100.0, closed_at=f"2025-01-{i+1:02d}") for i in range(10)]
        t = ValidationThresholds(minimum_trades=2, fee_rate=0.0, slippage_rate=0.0)
        report = validate_with_oos(trades, group_by=("strategy",), thresholds=t, train_ratio=0.7)
        for key, val in report.items():
            assert "in_sample" in val
            assert "out_of_sample" in val
            assert "consistent" in val
            assert "both_validated" in val


class TestGenerateValidationReport:
    def test_report_structure(self):
        trades = [
            _make_trade(pnl=100.0, strategy="scalp", symbol="BTCUSD", closed_at="2025-01-01"),
            _make_trade(pnl=-50.0, strategy="scalp", symbol="BTCUSD", closed_at="2025-01-02"),
        ]
        t = ValidationThresholds(minimum_trades=1, fee_rate=0.0, slippage_rate=0.0)
        report = generate_validation_report(trades, group_by=("strategy",), thresholds=t)
        assert "thresholds" in report
        assert "summary" in report
        assert "groups" in report
        assert report["summary"]["total_groups"] == 1
        assert report["summary"]["total_closed_trades"] == 2

    def test_empty_trades(self):
        report = generate_validation_report([])
        assert report["summary"]["total_groups"] == 0
        assert report["summary"]["validation_rate"] == 0.0