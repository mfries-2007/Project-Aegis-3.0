"""Excel export of completed trades with a summed PnL total."""

from reports.excel_export import (
    _load_rows,
    build_workbook,
    export_trades_workbook,
    normalize_paper_trade,
    normalize_signal_trade,
    summarize,
)


def signal_trade():
    return {
        "id": 7,
        "symbol": "BTCUSD",
        "strategy": "Trend Following",
        "side": "BUY",
        "entry": 60000,
        "stop_loss": 59500,
        "take_profit": 70000,
        "exit_price": 70000,
        "pnl": 10.0,
        "r_multiple": 2.0,
        "confidence": 82,
        "result": "WIN",
        "timestamp": "2026-09-17T10:20:00",
        "quantity": 0.001,
        "leverage": 10,
        "fees": 65.0,
        "pnl_per_unit": 10000,
    }


def paper_trade():
    return {
        "id": "abc123",
        "symbol": "ETHUSD",
        "side": "BUY",
        "quantity": 2,
        "entry_price": 100,
        "stop_loss": 95,
        "take_profit": 110,
        "status": "CLOSED",
        "opened_at": "2026-09-17T10:00:00Z",
        "remaining_quantity": 0,
        "exit_price": 110,
        "closed_at": "2026-09-17T10:20:00Z",
        "close_reason": "TAKE_PROFIT",
        "strategy": "Trend Following",
        "timeframe": "1m",
        "leverage": 1,
        "realized_pnl": 10.0,
        "fees": 0.5,
        "metadata": {"source": "PAPER_MANUAL", "confidence": 77},
        "exits": [],
    }


def test_normalize_signal_trade_maps_all_fields():
    row = normalize_signal_trade(signal_trade())

    assert row["pnl"] == 10.0
    assert row["quantity"] == 0.001
    assert row["fees"] == 65.0
    assert row["source"] == "SIGNAL"
    assert row["result"] == "WIN"


def test_normalize_paper_trade_maps_all_fields():
    row = normalize_paper_trade(paper_trade())

    assert row["pnl"] == 10.0
    assert row["quantity"] == 0
    assert row["symbol"] == "ETHUSD"
    assert row["source"] == "PAPER_MANUAL"
    assert row["result"] == "TAKE_PROFIT"


def test_summarize_totals_pnl_and_win_rate():
    rows = [
        normalize_signal_trade(signal_trade()),
        normalize_paper_trade(paper_trade()),
        # A losing trade.
        normalize_signal_trade({**signal_trade(), "id": 8, "pnl": -4.0}),
    ]

    stats = summarize(rows)

    assert stats["trades"] == 3
    assert stats["total_pnl"] == 16.0
    assert stats["total_fees"] == 130.5
    assert stats["wins"] == 2
    assert stats["losses"] == 1
    assert round(stats["win_rate"], 1) == 66.7


def test_build_workbook_totals_row_is_bolded_sum(tmp_path):
    rows = _load_rows(
        completed_trades=[signal_trade()],
        paper_trades=[paper_trade()],
    )
    workbook = build_workbook(rows)
    trades = workbook["Trades"]
    summary = workbook["Summary"]

    header = [cell.value for cell in trades[1]]
    assert header[15] == "pnl"
    assert trades.max_row == 4  # header + 2 trades + TOTAL

    total_row = [cell.value for cell in trades[trades.max_row]]
    assert total_row[0] == "TOTAL"
    assert total_row[15] == 20.0  # 10 + 10
    assert total_row[13] == 65.5  # summed fees

    labels = {
        summary.cell(row=row, column=1).value: summary.cell(row=row, column=2).value
        for row in range(1, 9)
    }
    assert labels["Closed trades"] == 2
    assert labels["Total PnL"] == 20.0


def test_export_writes_real_xlsx_file(tmp_path):
    path = export_trades_workbook(
        destination=tmp_path / "trades.xlsx",
        completed_trades=[signal_trade()],
        paper_trades=[paper_trade()],
    )

    assert path.exists()
    assert path.stat().st_size > 0
    assert path.suffix == ".xlsx"


def test_open_trades_are_excluded():
    rows = _load_rows(
        completed_trades=[{**signal_trade(), "exit_price": None}],
        paper_trades=[{**paper_trade(), "status": "OPEN"}],
    )

    assert rows == []
