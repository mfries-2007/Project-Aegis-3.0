"""Tests for backtesting.validation_pipeline — Phase 10 integration."""

import pytest

from backtesting.validation_pipeline import (
    P0_2_NOMINAL_WIN_RATE,
    build_aegis_thresholds,
    normalize_journal_record,
    normalize_paper_trade,
    validate_from_journal,
    validate_from_paper_trading,
    generate_strategy_scorecard,
    filter_approved_setups,
)
from backtesting.strategy_validator import ValidationThresholds


@pytest.fixture
def sample_journal_records():
    """Generate 35 winning trades and 5 losing trades for BTCUSD bos_choch."""
    records = []
    for i in range(35):
        records.append({
            "record_id": f"win-{i}",
            "symbol": "BTCUSD",
            "strategy": "bos_choch",
            "timeframe": "5m",
            "timestamp": f"2026-09-{10 + (i % 7):02d}T12:00:00+00:00",
            "signal": "LONG",
            "entry_price": 65000.0,
            "exit_price": 65500.0,
            "stop_loss": 64800.0,
            "take_profit_targets": [65600.0],
            "quantity": 0.01,
            "realized_pnl": 5.0,
            "market_regime": "trending",
            "session": "london",
            "drawdown_context": {"high_water_mark": 65600.0, "low_water_mark": 64900.0},
        })
    for i in range(5):
        records.append({
            "record_id": f"loss-{i}",
            "symbol": "BTCUSD",
            "strategy": "bos_choch",
            "timeframe": "5m",
            "timestamp": f"2026-09-{15 + i:02d}T12:00:00+00:00",
            "signal": "LONG",
            "entry_price": 65000.0,
            "exit_price": 64800.0,
            "stop_loss": 64800.0,
            "take_profit_targets": [65600.0],
            "quantity": 0.01,
            "realized_pnl": -2.0,
            "market_regime": "trending",
            "session": "london",
            "drawdown_context": {"high_water_mark": 65100.0, "low_water_mark": 64750.0},
        })
    return records


@pytest.fixture
def sample_paper_trades():
    """Paper trading format records."""
    trades = []
    for i in range(32):
        trades.append({
            "symbol": "ETHUSD",
            "strategy": "pullback_engine",
            "resolution": "15m",
            "direction": "BUY",
            "entry_price": 3000.0,
            "exit_price": 3050.0,
            "stop_loss": 2980.0,
            "take_profit": 3060.0,
            "quantity": 0.1,
            "realized_pnl": 5.0,
            "status": "CLOSED",
            "closed_at": f"2026-09-{10 + (i % 7):02d}T12:00:00",
            "metadata": {"session": "new_york", "regime": "ranging"},
        })
    for i in range(3):
        trades.append({
            "symbol": "ETHUSD",
            "strategy": "pullback_engine",
            "resolution": "15m",
            "direction": "BUY",
            "entry_price": 3000.0,
            "exit_price": 2975.0,
            "stop_loss": 2980.0,
            "take_profit": 3060.0,
            "quantity": 0.1,
            "realized_pnl": -2.5,
            "status": "CLOSED",
            "closed_at": f"2026-09-{16 + i:02d}T12:00:00",
            "metadata": {"session": "new_york", "regime": "ranging"},
        })
    return trades


class TestBuildAegisThresholds:
    def test_default_p0_2_policy(self):
        t = build_aegis_thresholds()
        # P0-2: the nominal win rate is one term of the composite, and it
        # is the SAME number the validity gate uses (ValidationThresholds),
        # so the gate and the approval bar cannot disagree.
        assert t.target_win_rate == 80.0
        assert ValidationThresholds().target_win_rate == 80.0
        # One number, two readers: the approval bar borrows it.
        assert P0_2_NOMINAL_WIN_RATE == t.target_win_rate
        assert t.minimum_profit_factor == 1.5
        assert t.max_consecutive_losses == 5

    def test_custom_override(self):
        t = build_aegis_thresholds(target_win_rate=90.0, minimum_trades=50)
        assert t.target_win_rate == 90.0
        assert t.minimum_trades == 50


class TestNormalizeJournalRecord:
    def test_basic_mapping(self):
        record = {
            "symbol": "BTCUSD",
            "strategy": "bos_choch",
            "timeframe": "5m",
            "signal": "LONG",
            "entry_price": 65000.0,
            "exit_price": 65500.0,
            "stop_loss": 64800.0,
            "take_profit_targets": [65600.0],
            "quantity": 0.01,
            "realized_pnl": 5.0,
            "timestamp": "2026-09-17T12:00:00",
            "market_regime": "trending",
            "session": "london",
        }
        result = normalize_journal_record(record)
        assert result["symbol"] == "BTCUSD"
        assert result["side"] == "BUY"
        assert result["status"] == "CLOSED"
        assert result["take_profit"] == 65600.0
        assert result["metadata"]["regime"] == "trending"

    def test_short_signal_inference(self):
        record = {"signal": "SHORT", "entry_price": 100, "exit_price": 95}
        result = normalize_journal_record(record)
        assert result["side"] == "SELL"

    def test_open_trade_status(self):
        record = {"entry_price": 100, "exit_price": 0}
        result = normalize_journal_record(record)
        assert result["status"] == "OPEN"


class TestNormalizePaperTrade:
    def test_basic_mapping(self):
        trade = {
            "symbol": "ETHUSD",
            "strategy": "pullback",
            "direction": "BUY",
            "entry_price": 3000.0,
            "exit_price": 3050.0,
            "stop_loss": 2980.0,
            "take_profit": 3060.0,
            "quantity": 0.1,
            "realized_pnl": 5.0,
            "status": "CLOSED",
        }
        result = normalize_paper_trade(trade)
        assert result["side"] == "BUY"
        assert result["status"] == "CLOSED"
        assert result["take_profit"] == 3060.0


class TestValidateFromJournal:
    def test_full_report_structure(self, sample_journal_records):
        report = validate_from_journal(sample_journal_records)
        assert "summary" in report
        assert "groups" in report
        assert "thresholds" in report
        assert report["thresholds"]["target_win_rate"] == 80.0
        assert report["summary"]["total_closed_trades"] == 40

    def test_metrics_include_r_multiple(self, sample_journal_records):
        report = validate_from_journal(sample_journal_records)
        groups = report["groups"]
        for key, result in groups.items():
            metrics = result["metrics"]
            assert "avg_r_multiple" in metrics
            assert "avg_mfe" in metrics
            assert "avg_mae" in metrics
            assert "mfe_mae_ratio" in metrics


class TestValidateFromPaperTrading:
    def test_full_report(self, sample_paper_trades):
        report = validate_from_paper_trading(sample_paper_trades)
        assert report["summary"]["total_closed_trades"] == 35


class TestScorecardAndFiltering:
    def test_scorecard_generation(self, sample_journal_records):
        report = validate_from_journal(sample_journal_records)
        scorecard = generate_strategy_scorecard(report)
        assert len(scorecard) > 0
        entry = scorecard[0]
        assert "setup" in entry
        assert "win_rate" in entry
        assert "avg_r_multiple" in entry
        assert "mfe_mae_ratio" in entry
        assert "meets_p0_2_bar" in entry

    def test_filter_approved_setups(self, sample_journal_records):
        report = validate_from_journal(sample_journal_records)
        scorecard = generate_strategy_scorecard(report)
        # 35/40 = 87.5% net win rate and a ~9.8 profit factor, so it
        # clears the P0-2 composite.
        approved = filter_approved_setups(scorecard)
        assert len(approved) >= 1
        for entry in approved:
            assert entry["meets_p0_2_bar"] is True
            assert entry["win_rate"] >= 65.0
            assert entry["trades"] >= 30
            assert entry["validated"] is True
        # The filter and the scorecard's own verdict must agree -- their
        # disagreement is the defect P0-2 removes.
        assert [e["setup"] for e in approved] == [
            e["setup"] for e in scorecard if e["meets_p0_2_bar"]
        ]

    def test_scorecard_reports_the_bar_that_binds(
        self, sample_journal_records
    ):
        report = validate_from_journal(sample_journal_records)
        scorecard = generate_strategy_scorecard(report)
        assert len(scorecard) > 0
        for entry in scorecard:
            bar = entry["effective_win_rate_bar"]
            assert bar["binding"] in ("nominal", "wilson")
            # The reported bar is never BELOW the configured nominal floor.
            assert bar["binding_pct"] >= bar["nominal_pct"]

    def test_filter_rejects_low_winrate(self):
        scorecard = [{
            "setup": "bad_strategy|BTCUSD",
            "trades": 50,
            "win_rate": 60.0,
            "avg_r_multiple": 0.5,
            "avg_mfe": 10.0,
            "avg_mae": 8.0,
            "mfe_mae_ratio": 1.25,
            "profit_factor": 1.2,
            "expectancy": 1.0,
            "max_drawdown": 5.0,
            "validated": False,
            "meets_p0_2_bar": False,
        }]
        approved = filter_approved_setups(scorecard)
        assert len(approved) == 0

    def test_small_sample_of_wins_is_not_approved(self):
        """P0-2: a perfect win rate over 3 trades is not evidence.

        The stale `meets_p0_2_bar` flag is deliberately True: the filter
        recomputes the bar from the numbers rather than trusting the flag,
        so the entry is rejected anyway.
        """
        scorecard = [{
            "setup": "thin|BTCUSD",
            "trades": 3,
            "win_rate": 100.0,
            "avg_r_multiple": 2.0,
            "profit_factor": 5.0,
            "expectancy": 10.0,
            "max_drawdown": 0.0,
            "max_drawdown_pct": 0.0,
            "validated": True,
            "meets_p0_2_bar": True,
        }]
        assert filter_approved_setups(scorecard) == []

    def test_low_winrate_with_a_real_sample_is_not_approved(self):
        """P0-2: 60% over 120 trades is under the nominal floor."""
        scorecard = [{
            "setup": "soft|ETHUSD",
            "trades": 120,
            "win_rate": 60.0,
            "avg_r_multiple": 1.0,
            "profit_factor": 1.8,
            "expectancy": 2.0,
            "max_drawdown": 5.0,
            "max_drawdown_pct": 1.0,
            "validated": True,
        }]
        assert filter_approved_setups(scorecard) == []