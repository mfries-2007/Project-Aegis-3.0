"""
Tests for the Excel trade recorder.

The property that matters most here is honesty about bad input. The
stores this reads currently contain fixture and smoke-test rows
alongside real ones, and the Summary sheet used to print their P&L with
no marker at all -- so a workbook full of impossible numbers looked
exactly like a workbook full of results.
"""

import pytest

from tools import trade_excel_export as ex


class TestNotional:
    def test_notional_from_quantity_and_entry(self):
        assert ex._notional(
            {"quantity": 100.0, "entry_price": 2.0}
        ) == pytest.approx(200.0)

    def test_notional_is_absolute(self):
        assert ex._notional(
            {"quantity": -100.0, "entry_price": 2.0}
        ) == pytest.approx(200.0)

    def test_missing_fields_give_none_not_zero(self):
        """A row that never recorded size must not read as a $0 trade."""
        assert ex._notional({}) is None
        assert ex._notional({"quantity": 10.0}) is None
        assert ex._notional({"entry_price": 10.0}) is None


class TestSuspectMarker:
    def test_oversized_trade_is_marked(self):
        trades = [{
            "symbol": "DOGEUSD", "mode": "SWING",
            "quantity": 169200.0, "entry_price": 0.09216,
            "net_pnl": -218.42, "fees": 18.52,
        }]
        rows = ex.build_summary(trades)
        assert rows[0]["suspect_notional"]
        assert "1/1" in rows[0]["suspect_notional"]

    def test_plausible_trade_is_not_marked(self):
        trades = [{
            "symbol": "BTCUSD", "mode": "SCALP",
            "quantity": 0.001, "entry_price": 64000.0,
            "net_pnl": 1.0,
        }]
        rows = ex.build_summary(trades)
        assert rows[0]["suspect_notional"] == ""

    def test_mixed_cell_reports_the_count(self):
        trades = [
            {"symbol": "BTCUSD", "mode": "SWING", "quantity": 0.001,
             "entry_price": 64000.0, "net_pnl": 1.0},
            {"symbol": "BTCUSD", "mode": "SWING", "quantity": 5.0,
             "entry_price": 64000.0, "net_pnl": -2.0},
        ]
        rows = ex.build_summary(trades)
        assert "1/2" in rows[0]["suspect_notional"]

    def test_marker_does_not_change_the_pnl_numbers(self):
        """The marker annotates; it must not silently alter figures."""
        base = {"symbol": "X", "mode": "SWING", "net_pnl": -5.0,
                "fees": 1.0, "gross_pnl": -4.0}
        clean = ex.build_summary([dict(base, quantity=0.01,
                                       entry_price=100.0)])
        dirty = ex.build_summary([dict(base, quantity=100.0,
                                       entry_price=100.0)])
        assert clean[0]["net_pnl"] == dirty[0]["net_pnl"] == -5.0
        assert clean[0]["suspect_notional"] == ""
        assert dirty[0]["suspect_notional"]

    def test_suspicious_notional_column_exists(self):
        assert "suspect_notional" in ex.SUMMARY_COLUMNS

    def test_threshold_is_a_positive_number(self):
        assert ex.SUSPICIOUS_NOTIONAL > 0


class TestSummaryMaths:
    def test_expectancy_is_net_over_trades(self):
        trades = [
            {"symbol": "S", "mode": "SWING", "net_pnl": 10.0},
            {"symbol": "S", "mode": "SWING", "net_pnl": -4.0},
        ]
        row = ex.build_summary(trades)[0]
        assert row["trades"] == 2
        assert row["wins"] == 1
        assert row["net_pnl"] == pytest.approx(6.0)
        assert row["expectancy"] == pytest.approx(3.0)

    def test_fees_are_reported_separately(self):
        """Fees are the dominant cost term; they are never netted away."""
        row = ex.build_summary([
            {"symbol": "S", "mode": "SWING", "net_pnl": 1.0, "fees": 2.5}
        ])[0]
        assert row["fees"] == pytest.approx(2.5)
        assert row["net_pnl"] == pytest.approx(1.0)

    def test_profit_factor_is_blank_with_no_losses(self):
        row = ex.build_summary([
            {"symbol": "S", "mode": "SWING", "net_pnl": 5.0}
        ])[0]
        assert row["profit_factor"] is None

    def test_collection_trades_are_keyed_separately(self):
        rows = ex.build_summary([
            {"symbol": "S", "mode": "SWING", "net_pnl": 1.0},
            {"symbol": "S", "mode": "SWING", "net_pnl": -50.0,
             "collection_mode": "data_collection"},
        ])
        modes = sorted(r["mode"] for r in rows)
        assert "SWING" in modes
        assert any("COLLECTION" in m for m in modes)


class TestWorkbook:
    def test_workbook_writes_all_sheets(self, tmp_path):
        path = tmp_path / "out.xlsx"
        ex.write_workbook(path)
        from openpyxl import load_workbook

        book = load_workbook(path)
        for sheet in ("Trades", "Entries", "Exits", "Summary"):
            assert sheet in book.sheetnames

    def test_summary_sheet_carries_the_marker_column(self, tmp_path):
        from openpyxl import load_workbook

        path = tmp_path / "out2.xlsx"
        ex.write_workbook(path)
        header = [c.value for c in load_workbook(path)["Summary"][1]]
        assert "suspect_notional" in header

    def test_missing_input_files_do_not_raise(self, tmp_path, monkeypatch):
        """The exporter runs on a schedule over files others append to."""
        monkeypatch.setattr(ex, "COMPLETED_TRADES", tmp_path / "nope.jsonl")
        monkeypatch.setattr(ex, "PAPER_TRADES", tmp_path / "nope2.jsonl")
        ex.write_workbook(tmp_path / "empty.xlsx")