"""PnL correctness for signal-tracked trades (TradeManager + TradeDatabase)."""

import sqlite3

from decision.execution.trade_manager import TradeManager
from storage.database.trade_database import TradeDatabase


class MemoryDatabase(TradeDatabase):
    """TradeDatabase writing to a temp file instead of the real store."""

    def __init__(self, tmp_path):
        self.DB_PATH = tmp_path / "aegis.db"
        self.connection = sqlite3.connect(self.DB_PATH)
        self.create_table()
        self.migrate()


def make_manager(tmp_path, fee_rate=0.0):
    manager = TradeManager(fee_rate=fee_rate)
    manager.trade_db = MemoryDatabase(tmp_path)
    return manager


def open_long(manager):
    manager.open_trade(
        {
            "signal_id": "BTCUSD-BUY-test0001",
            "symbol": "BTCUSD",
            "side": "BUY",
            "entry": 60000,
            "stop_loss": 59500,
            "take_profit": 70000,
            "quantity": 0.001,
            "leverage": 10,
        }
    )


def test_small_position_pnl_is_monetary_not_price_difference(tmp_path):
    manager = make_manager(tmp_path)
    open_long(manager)

    closed = manager.close_trade(70000, "TAKE PROFIT")

    # 0.001 BTC from 60000 to 70000 = $10, not $10,000.
    assert closed["pnl"] == 10
    assert closed["pnl_per_unit"] == 10000
    assert closed["result"] == "WIN"
    assert closed["quantity"] == 0.001
    assert closed["leverage"] == 10
    assert manager.active_trade is None


def test_loss_is_negative_monetary_value(tmp_path):
    manager = make_manager(tmp_path)
    manager.open_trade(
        {
            "signal_id": "ETHUSD-SELL-test0002",
            "symbol": "ETHUSD",
            "side": "SELL",
            "entry": 3000,
            "stop_loss": 3100,
            "take_profit": 2800,
            "quantity": 0.5,
            "leverage": 5,
        }
    )

    closed = manager.close_trade(3100, "STOP LOSS")

    # Short 0.5 ETH from 3000 stopped at 3100 = -$50.
    assert closed["pnl"] == -50
    assert closed["pnl_per_unit"] == -100
    assert closed["result"] == "LOSS"


def test_fees_reduce_pnl_both_sides(tmp_path):
    manager = make_manager(tmp_path, fee_rate=0.001)
    manager.open_trade(
        {
            "signal_id": "BTCUSD-BUY-test0003",
            "symbol": "BTCUSD",
            "side": "BUY",
            "entry": 100,
            "stop_loss": 90,
            "take_profit": 120,
            "quantity": 1,
            "leverage": 1,
        }
    )

    closed = manager.close_trade(120, "TAKE PROFIT")

    # Price difference 20 minus fees (100+120)*1*0.001 = 0.22.
    assert closed["fees"] == 0.22
    assert closed["pnl"] == 19.78


def test_r_multiple_uses_planned_risk(tmp_path):
    manager = make_manager(tmp_path)
    manager.open_trade(
        {
            "signal_id": "BTCUSD-BUY-test0004",
            "symbol": "BTCUSD",
            "side": "BUY",
            "entry": 100,
            "stop_loss": 90,
            "take_profit": 130,
            "quantity": 2,
            "leverage": 1,
        }
    )

    closed = manager.close_trade(130, "TAKE PROFIT")

    # Planned risk = 10 * 2 = 20; realized = 60; R = 3.0.
    assert closed["r"] == 3.0


def test_break_even_result_label(tmp_path):
    manager = make_manager(tmp_path)
    manager.open_trade(
        {
            "signal_id": "BTCUSD-BUY-test0005",
            "symbol": "BTCUSD",
            "side": "BUY",
            "entry": 100,
            "stop_loss": 100,
            "take_profit": 110,
            "quantity": 1,
            "leverage": 1,
        }
    )

    closed = manager.close_trade(100, "MANUAL")

    assert closed["pnl"] == 0
    assert closed["result"] == "BREAK EVEN"


def test_database_roundtrip_persists_size_fields(tmp_path):
    database = MemoryDatabase(tmp_path)
    database.save_trade(
        {
            "symbol": "BTCUSD",
            "strategy": "Trend Following",
            "side": "BUY",
            "entry": 60000,
            "stop_loss": 59500,
            "take_profit": 70000,
            "exit": 70000,
            "pnl": 10,
            "r": 2.0,
            "confidence": 82,
            "result": "WIN",
            "quantity": 0.001,
            "leverage": 10,
            "fees": 65.0,
            "pnl_per_unit": 10000,
        }
    )

    rows = database.all()

    assert len(rows) == 1
    row = rows[0]
    assert row["quantity"] == 0.001
    assert row["leverage"] == 10
    assert row["fees"] == 65.0
    assert row["pnl_per_unit"] == 10000
    assert row["pnl"] == 10
