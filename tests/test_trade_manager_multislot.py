"""Env-gated multi-slot TradeManager (D9 follow-through, 2026-10-23).

The live trade manager mirrors the backtest engine's
MAX_OPEN_POSITIONS knob: AEGIS_MAX_OPEN_POSITIONS concurrent slots,
default 1 = the exact live behaviour of today (one stored trade; later
opens returned unstamped and not stored). The primary slot
(`active_trade`) is what every existing caller sees, so the
one-position contract holds regardless of the slot count. D9 measured
the single-slot ceiling as the cause of the ETH swing frequency
shortfall; live stays single-slot until the operator opts in via env.
"""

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


def _trade(suffix, entry=60000.0, stop=59500.0, tp=70000.0):
    return {
        "signal_id": f"BTCUSD-BUY-{suffix}",
        "symbol": "BTCUSD",
        "side": "BUY",
        "entry": entry,
        "stop_loss": stop,
        "take_profit": tp,
        "quantity": 0.001,
        "leverage": 10,
    }


def test_default_is_single_slot_unchanged(tmp_path, monkeypatch):
    """No env: the second open is returned but NOT stored, exactly the
    legacy behaviour every live caller was built against."""
    monkeypatch.delenv("AEGIS_MAX_OPEN_POSITIONS", raising=False)
    manager = make_manager(tmp_path)

    first = _trade("one")
    second = _trade("two")

    assert manager.open_trade(first) is not None
    assert manager.active_trade is first
    assert manager.can_open() is False

    # Legacy contract: the call returns the dict, unstamped, and the
    # manager still holds only the first trade.
    returned = manager.open_trade(second)
    assert returned is second
    assert "state" not in second
    assert manager.active_trade is first
    assert manager.current() is first


def test_two_slots_open_with_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_MAX_OPEN_POSITIONS", "2")
    manager = make_manager(tmp_path)

    first = _trade("one")
    second = _trade("two")

    manager.open_trade(first)
    manager.open_trade(second)

    assert first.get("state") == "OPEN"
    assert second.get("state") == "OPEN"
    # Primary slot is what the decision layer and every existing
    # caller continue to see.
    assert manager.active_trade is first
    assert manager.can_open() is False


def test_close_primary_promotes_second_slot(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_MAX_OPEN_POSITIONS", "2")
    manager = make_manager(tmp_path)

    first = _trade("one")
    second = _trade("two")
    manager.open_trade(first)
    manager.open_trade(second)

    closed = manager.close_trade(70000.0, "TAKE PROFIT")

    assert closed is first
    assert closed["result"] == "WIN"
    assert manager.active_trade is second
    # The freed slot re-opens the gate.
    assert manager.can_open() is True


def test_manage_closes_later_slot_on_stop(tmp_path, monkeypatch):
    """manage() enforces SL/TP on later slots too, and a later-slot
    STOP still arms the same-symbol cooldown."""
    monkeypatch.setenv("AEGIS_MAX_OPEN_POSITIONS", "2")
    manager = make_manager(tmp_path)

    first = _trade("one")          # primary, far from any level
    second = _trade("two")         # SL 59500
    manager.open_trade(first)
    manager.open_trade(second)

    # 59000 crosses the second trade's stop but not the primary's
    # (identical geometry here -- the primary is checked the same
    # candle and also stops; use a wider primary stop to isolate).
    first["stop_loss"] = 50000.0
    status = manager.manage(59000.0)

    # The primary survived; the later slot was closed at its stop.
    assert status["status"] == "OPEN"
    assert status["closed"] is False
    assert manager.active_trade is first

    # The stopped later slot armed the cooldown: a same-symbol
    # re-entry is refused now.
    third = _trade("three")
    assert "BTCUSD" in manager._stop_cooldown_until
    manager.open_trade(third)
    assert "state" not in third
    assert manager.active_trade is first


def test_active_trade_setter_none_clears_all_slots(tmp_path, monkeypatch):
    """backtesting.backtest_engine.run() resets live state with
    `trade_manager.active_trade = None`; that must clear EVERY slot."""
    monkeypatch.setenv("AEGIS_MAX_OPEN_POSITIONS", "2")
    manager = make_manager(tmp_path)

    manager.open_trade(_trade("one"))
    manager.open_trade(_trade("two"))
    assert manager.can_open() is False

    manager.active_trade = None

    assert manager.active_trade is None
    assert manager.current() is None
    assert manager.can_open() is True


def test_invalid_env_falls_back_to_one_slot(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_MAX_OPEN_POSITIONS", "banana")
    manager = make_manager(tmp_path)

    assert manager._max_slots() == 1
    manager.open_trade(_trade("one"))
    assert manager.can_open() is False
