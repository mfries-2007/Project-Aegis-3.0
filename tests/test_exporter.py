"""Tests for reports.exporter module."""

import json
from pathlib import Path

import pytest

from reports.exporter import (
    TRADE_FIELDS,
    SNAPSHOT_FIELDS,
    _build_table_data,
    export_snapshots_to_excel,
    export_summary_to_excel,
    export_summary_to_pdf,
    export_trades_to_excel,
    export_trades_to_pdf,
    load_all_trades,
    load_snapshots_from_jsonl,
    load_trades_from_jsonl,
)


@pytest.fixture
def sample_trades():
    return [
        {
            "id": "t1",
            "symbol": "BTCUSD",
            "side": "BUY",
            "quantity": 1.0,
            "entry_price": 50000.0,
            "exit_price": 51000.0,
            "stop_loss": 49000.0,
            "take_profit": 52000.0,
            "leverage": 1.0,
            "strategy": "scalp",
            "timeframe": "1m",
            "status": "CLOSED",
            "realized_pnl": 1000.0,
            "fees": 5.0,
            "opened_at": "2025-01-01T00:00:00+00:00",
            "closed_at": "2025-01-01T01:00:00+00:00",
            "close_reason": "take_profit",
        },
        {
            "id": "t2",
            "symbol": "ETHUSD",
            "side": "SELL",
            "quantity": 2.0,
            "entry_price": 3000.0,
            "exit_price": 3100.0,
            "stop_loss": 3200.0,
            "take_profit": 2800.0,
            "leverage": 2.0,
            "strategy": "swing",
            "timeframe": "1h",
            "status": "CLOSED",
            "realized_pnl": -200.0,
            "fees": 3.0,
            "opened_at": "2025-01-02T00:00:00+00:00",
            "closed_at": "2025-01-02T06:00:00+00:00",
            "close_reason": "stop_loss",
        },
        {
            "id": "t3",
            "symbol": "BTCUSD",
            "side": "BUY",
            "quantity": 0.5,
            "entry_price": 52000.0,
            "status": "OPEN",
            "realized_pnl": 0.0,
            "fees": 0.0,
        },
    ]


@pytest.fixture
def sample_snapshots():
    return [
        {
            "timestamp": "2025-01-01T00:00:00+00:00",
            "balance": 10000.0,
            "equity": 10500.0,
            "available_margin": 9000.0,
            "unrealized_pnl": 500.0,
            "realized_pnl": 200.0,
            "open_positions": 2,
        },
        {
            "timestamp": "2025-01-02T00:00:00+00:00",
            "balance": 10200.0,
            "equity": 10100.0,
            "available_margin": 9500.0,
            "unrealized_pnl": -100.0,
            "realized_pnl": 300.0,
            "open_positions": 1,
        },
    ]


# --- Data loading tests ---


class TestLoadTradesFromJsonl:
    def test_load_valid_file(self, tmp_path):
        f = tmp_path / "trades.jsonl"
        f.write_text('{"id":"1","symbol":"BTC"}\n{"id":"2","symbol":"ETH"}\n')
        result = load_trades_from_jsonl(f)
        assert len(result) == 2
        assert result[0]["id"] == "1"

    def test_skip_malformed_lines(self, tmp_path):
        f = tmp_path / "trades.jsonl"
        f.write_text('{"id":"1"}\nnot-json\n{"id":"2"}\n')
        result = load_trades_from_jsonl(f)
        assert len(result) == 2

    def test_skip_blank_lines(self, tmp_path):
        f = tmp_path / "trades.jsonl"
        f.write_text('{"id":"1"}\n\n\n{"id":"2"}\n')
        result = load_trades_from_jsonl(f)
        assert len(result) == 2

    def test_missing_file(self, tmp_path):
        result = load_trades_from_jsonl(tmp_path / "nonexistent.jsonl")
        assert result == []

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.jsonl"
        f.write_text("")
        assert load_trades_from_jsonl(f) == []


class TestLoadAllTrades:
    def test_scans_directory(self, tmp_path):
        trades_dir = tmp_path / "trades"
        trades_dir.mkdir()
        (trades_dir / "btc.jsonl").write_text('{"symbol":"BTC"}\n')
        (trades_dir / "eth.jsonl").write_text('{"symbol":"ETH"}\n')
        result = load_all_trades(tmp_path)
        assert len(result) == 2

    def test_no_trades_dir(self, tmp_path):
        assert load_all_trades(tmp_path) == []


class TestLoadSnapshots:
    def test_load_valid(self, tmp_path):
        f = tmp_path / "snap.jsonl"
        f.write_text('{"balance":100}\n{"balance":200}\n')
        result = load_snapshots_from_jsonl(f)
        assert len(result) == 2
        assert result[1]["balance"] == 200


# --- Excel export tests ---


class TestExportTradesToExcel:
    def test_creates_file(self, tmp_path, sample_trades):
        out = tmp_path / "trades.xlsx"
        result = export_trades_to_excel(sample_trades, out)
        assert result == out
        assert out.exists()
        assert out.stat().st_size > 0

    def test_custom_fields(self, tmp_path, sample_trades):
        out = tmp_path / "trades.xlsx"
        export_trades_to_excel(sample_trades, out, fields=["id", "symbol", "status"])
        assert out.exists()

    def test_empty_trades(self, tmp_path):
        out = tmp_path / "empty.xlsx"
        export_trades_to_excel([], out)
        assert out.exists()

    def test_creates_parent_dirs(self, tmp_path, sample_trades):
        out = tmp_path / "sub" / "dir" / "trades.xlsx"
        export_trades_to_excel(sample_trades, out)
        assert out.exists()

    def test_nested_dict_flattened(self, tmp_path):
        trades = [{"id": "1", "metadata": {"key": "val"}}]
        out = tmp_path / "nested.xlsx"
        export_trades_to_excel(trades, out, fields=["id", "metadata"])
        assert out.exists()


class TestExportSnapshotsToExcel:
    def test_creates_file(self, tmp_path, sample_snapshots):
        out = tmp_path / "snaps.xlsx"
        export_snapshots_to_excel(sample_snapshots, out)
        assert out.exists()


class TestExportSummaryToExcel:
    def test_creates_file(self, tmp_path, sample_trades):
        out = tmp_path / "summary.xlsx"
        export_summary_to_excel(sample_trades, out)
        assert out.exists()

    def test_empty_trades(self, tmp_path):
        out = tmp_path / "summary.xlsx"
        export_summary_to_excel([], out)
        assert out.exists()


# --- PDF export tests ---


class TestExportTradesToPdf:
    def test_creates_file(self, tmp_path, sample_trades):
        out = tmp_path / "trades.pdf"
        result = export_trades_to_pdf(sample_trades, out)
        assert result == out
        assert out.exists()
        assert out.stat().st_size > 0

    def test_empty_trades(self, tmp_path):
        out = tmp_path / "empty.pdf"
        export_trades_to_pdf([], out)
        assert out.exists()

    def test_custom_title(self, tmp_path, sample_trades):
        out = tmp_path / "custom.pdf"
        export_trades_to_pdf(sample_trades, out, title="Custom Report")
        assert out.exists()


class TestExportSummaryToPdf:
    def test_creates_file(self, tmp_path, sample_trades):
        out = tmp_path / "summary.pdf"
        export_summary_to_pdf(sample_trades, out)
        assert out.exists()

    def test_empty_trades(self, tmp_path):
        out = tmp_path / "summary.pdf"
        export_summary_to_pdf([], out)
        assert out.exists()


# --- Helper tests ---


class TestBuildTableData:
    def test_header_row(self, sample_trades):
        data = _build_table_data(sample_trades, ["id", "symbol"])
        assert data[0] == ["id", "symbol"]

    def test_row_count(self, sample_trades):
        data = _build_table_data(sample_trades, ["id"])
        assert len(data) == 4  # header + 3 rows

    def test_float_rounding(self):
        records = [{"price": 1.23456789}]
        data = _build_table_data(records, ["price"])
        assert data[1][0] == 1.2346

    def test_none_becomes_empty_string(self):
        records = [{"val": None}]
        data = _build_table_data(records, ["val"])
        assert data[1][0] == ""

    def test_missing_key_defaults_empty(self):
        records = [{"a": 1}]
        data = _build_table_data(records, ["a", "b"])
        assert data[1][1] == ""