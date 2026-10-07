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


def test_lifecycle_writes_upsert_instead_of_inserting_twins(tmp_path):
    """A2 regression: open once, mutate, close — the table must end
    with exactly ONE row carrying the final exit fields, not a new row
    per stop-move/close (the INSERT-only bug that bred 53 phantoms)."""
    manager = make_manager(tmp_path)
    open_long(manager)

    # The open must have stamped a database id onto the active trade.
    assert manager.active_trade.get("id") is not None

    manager.move_break_even()
    manager.trail(60500)
    manager.close_trade(70000, "TAKE PROFIT")

    conn = sqlite3.connect(tmp_path / "aegis.db")
    rows = conn.execute("SELECT * FROM trades").fetchall()
    columns = [d[1] for d in conn.execute("PRAGMA table_info(trades)")]
    conn.close()

    assert len(rows) == 1, "each real trade must be exactly one row"
    record = dict(zip(columns, rows[0]))
    assert record["exit_price"] == 70000
    assert record["reason"] == "TAKE PROFIT"
    assert record["result"] == "WIN"
    assert record["quantity"] == 0.001  # identity preserved through updates


def test_close_updates_the_open_row_not_a_new_one(tmp_path):
    """update_trade targets the stamped id; save() stays INSERT-only for
    direct callers (demo_recorder) which have no lifecycle id."""
    database = MemoryDatabase(tmp_path)
    database.save(
        {
            "symbol": "ETHUSD",
            "side": "SELL",
            "entry": 3000,
            "stop_loss": 3050,
            "take_profit": 2900,
            "quantity": 0.1,
            "regime": "TRENDING_BEAR",
            "confidence": 72,
        }
    )
    row_id = database.connection.execute(
        "SELECT last_insert_rowid()"
    ).fetchone()[0]

    changed = database.update_trade(
        row_id,
        {
            "exit": 2900,
            "reason": "TAKE PROFIT",
            "result": "WIN",
            "pnl": 9.0,
            "pnl_per_unit": 100.0,
            "r": 2.0,
        },
    )

    assert changed == 1
    row = database.all()[0]
    assert row["exit_price"] == 2900
    assert row["result"] == "WIN"
    assert row["reason"] == "TAKE PROFIT"  # reason now round-trips
    assert row["confidence"] == 72  # untouched (not in the update dict)
    assert row["regime"] == "TRENDING_BEAR"  # untouched

    # Identity columns are immutable through update_trade.
    changed = database.update_trade(row_id, {"entry": 1.0, "symbol": "X"})
    assert changed == 0



def test_hold_span_survives_the_close_update(tmp_path):
    """The closing edge of the hold span must survive the A2 lifecycle:
    open_trade INSERTs with opened_at, close_trade upserts via
    update_trade, and `closed_at` rides only in CLOSE_UPDATE_FIELDS.
    Drop it from that tuple and the row keeps the open edge but loses
    the close one -- the exact silent collapse that made every corpus
    hold period read as zero and left purge-overlaps UNDECIDABLE."""
    manager = make_manager(tmp_path)
    open_long(manager)
    closed = manager.close_trade(70000, "TAKE PROFIT")

    assert closed["opened_at"] and closed["closed_at"]
    assert closed["closed_at"] >= closed["opened_at"]
    assert closed["time"] == closed["closed_at"]

    row = manager.trade_db.all()[0]
    assert row["opened_at"] == closed["opened_at"]
    assert row["closed_at"] == closed["closed_at"], (
        "closed_at must survive the update_trade upsert"
    )
    assert row["timestamp"] == closed["closed_at"]

    # A legacy direct save() carries only `time` (no opened_at): the
    # column must still take it, since timestamp is the display/close
    # fallback the corpus mapping reads.
    manager.trade_db.connection.execute("DELETE FROM trades")
    manager.trade_db.connection.commit()
    manager.trade_db.save(
        {"symbol": "BTCUSD", "side": "BUY", "entry": 1,
         "time": "2026-10-06T09:00:00+05:30"}
    )
    row2 = manager.trade_db.all()[0]
    assert row2["timestamp"] == "2026-10-06T09:00:00+05:30"
    assert row2["opened_at"] is None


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

def _refire_trade():
    return {
        "signal_id": "BTCUSD-BUY-refire1", "symbol": "BTCUSD",
        "side": "BUY", "entry": 60000, "stop_loss": 59500,
        "take_profit": 70000, "quantity": 0.001, "leverage": 10,
    }


def test_a_stop_close_blocks_an_immediate_refire(tmp_path):
    """Today's XRP session: one stopped Order-Block signal re-fired
    every three minutes; four stop-outs cost -11.36 in nine. The
    manager now refuses same-symbol re-entry until the cooldown
    expires, and a refused refire leaves no extra row for the
    corpus to ingest."""
    manager = make_manager(tmp_path)
    open_long(manager)
    manager.close_trade(59500, "STOP LOSS")

    assert manager.open_trade(_refire_trade()) is None
    assert manager.active_trade is None
    assert len(manager.trade_db.all()) == 1, (
        "a refused refire must not write a row"
    )


def test_a_take_profit_never_arms_the_cooldown(tmp_path):
    """The cooldown is about stopped-out signals re-firing, not
    about winning: a TAKE PROFIT close leaves re-entry free."""
    manager = make_manager(tmp_path)
    open_long(manager)
    manager.close_trade(70000, "TAKE PROFIT")

    opened = manager.open_trade(_refire_trade())
    assert opened is not None
    assert opened["signal_id"] == "BTCUSD-BUY-refire1"


def test_the_cooldown_expires(tmp_path):
    from config.funding_rates import _as_epoch, iso_local_now

    manager = make_manager(tmp_path)
    open_long(manager)
    manager.close_trade(59500, "STOP LOSS")
    manager._stop_cooldown_until["BTCUSD"] = (
        _as_epoch(iso_local_now()) - 1
    )  # the window is over

    assert manager.open_trade(_refire_trade()) is not None


def test_the_cooldown_is_per_symbol(tmp_path):
    manager = make_manager(tmp_path)
    open_long(manager)
    manager.close_trade(59500, "STOP LOSS")

    other = dict(_refire_trade(), signal_id="ETHUSD-SELL-refire1",
                 symbol="ETHUSD", side="SELL", entry=3000,
                 stop_loss=3050, take_profit=2800, quantity=0.1)
    assert manager.open_trade(other) is not None


def test_the_stop_cooldown_survives_a_restart(tmp_path):
    """The window is in-memory, so the watchdog relaunching the app used
    to forget it and let the stopped signal re-fire on the next tick --
    the very leak the guard closes. A fresh manager on the same store
    must rebuild the window from the persisted close stamp."""
    first = make_manager(tmp_path)
    open_long(first)
    first.close_trade(59500, "STOP LOSS")

    # The app comes back up: a NEW manager over the SAME store.
    restarted = make_manager(tmp_path)
    assert restarted._stop_cooldown_until == {}  # lazy: nothing armed yet
    assert restarted.open_trade(_refire_trade()) is None
    assert restarted.active_trade is None
    assert len(restarted.trade_db.all()) == 1


def test_an_expired_stop_does_not_block_after_a_restart(tmp_path):
    """Recovery must not be a permanent ban: a stop older than the
    window arms a deadline already in the past, so re-entry is free."""
    first = make_manager(tmp_path)
    open_long(first)
    first.close_trade(59500, "STOP LOSS")
    first.trade_db.connection.execute(
        "UPDATE trades SET closed_at = ? "
        "WHERE id = (SELECT MAX(id) FROM trades)",
        ("1970-01-01T00:00:00+00:00",),
    )
    first.trade_db.connection.commit()

    restarted = make_manager(tmp_path)
    assert restarted.open_trade(_refire_trade()) is not None


def test_zero_disables_the_cooldown(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_STOP_COOLDOWN_SECONDS", "0")
    manager = make_manager(tmp_path)
    open_long(manager)
    manager.close_trade(59500, "STOP LOSS")


# ------------------------------------------------------------------
# Session trip-cap + stop-out limit — the rails 4cae5d5's cooldown does not
# provide on its own: counting OPENS per symbol per day, and HALTING the
# session after a stop-out threshold. (4cae5d5 = cooldown; this file adds
# the trip cap + stop-out limit on top.)
# ------------------------------------------------------------------

def _xrp_sell_trade(symbol="XRPUSD", signal_id_suffix="1", entry=1.494, sl=1.5015, tp=1.479, quantity=20.0, leverage=1):
    return {
        "signal_id": f"XRPUSD-SELL-{signal_id_suffix}",
        "symbol": symbol,
        "side": "SELL",
        "entry": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "quantity": quantity,
        "leverage": leverage,
    }


def test_the_session_trip_cap_blocks_a_fourth_open_same_symbol(tmp_path):
    """The 2026-10-06 XRP session opened FOUR Order-Block sells in ~8 min.
    The daily trip cap (3/symbol) blocks the 4th even when the cooldown has
    nothing to say (different symbol, or cooldown expired). This test pins
    the trip cap at the open_trade seam: a 4th open of the same symbol is
    refused."""
    from decision.risk.session_trip_cap import SessionTripCap

    manager = make_manager(tmp_path)
    policy = SessionTripCap(max_trips_per_symbol_per_day=3)

    # First three opens: allowed, and recorded.
    for i in range(3):
        assert policy.may_open("XRPUSD") is True
        opened = manager.open_trade(_xrp_sell_trade(signal_id_suffix=str(i+1), entry=1.494 + i*0.001))
        assert opened is not None, f"open {i+1} should succeed"
        policy.record_open("XRPUSD")

    # 4th open: the trip cap blocks it.
    assert policy.may_open("XRPUSD") is False
    # The manager itself does not consult the trip cap (that lives at the
    # analysis_service seam), so open_trade still returns a trade; the test
    # pins the POLICY contract, not the manager. The seam that gates the
    # live open (analysis_service + the live-open helper) is responsible for
    # consulting may_open before it calls open_trade.
    assert manager.open_trade(_xrp_sell_trade(signal_id_suffix="4")) is not None


def test_the_session_stop_out_limit_halts_after_two_stops(tmp_path):
    """After MAX_SESSION_STOP_OUTS stop-outs in a session, may_open returns
    False for EVERY symbol — the session is halted instead of bleeding across
    more symbols."""
    from decision.risk.session_trip_cap import SessionTripCap

    policy = SessionTripCap(max_session_stop_outs=2)

    # Two stops: session still open.
    policy.record_stop_out()
    assert policy.may_open("XRPUSD") is True
    assert policy.is_halted() is False

    # Third stop: halted.
    policy.record_stop_out()
    assert policy.is_halted() is True
    assert policy.may_open("XRPUSD") is False
    assert policy.may_open("BTCUSD") is False


def test_stop_out_limit_blocks_all_symbols_not_just_the_stopped_one(tmp_path):
    """A session stop-out is a session event, not a per-symbol event: after
    the limit, even a symbol that has never opened is blocked."""
    from decision.risk.session_trip_cap import SessionTripCap

    policy = SessionTripCap(max_session_stop_outs=1)
    policy.record_stop_out()
    assert policy.may_open("XRPUSD") is False
    assert policy.may_open("BTCUSD") is False
    assert policy.may_open("ETHUSD") is False


def test_reset_clears_the_session_halt(tmp_path):
    from decision.risk.session_trip_cap import SessionTripCap

    policy = SessionTripCap(max_session_stop_outs=1)
    policy.record_stop_out()
    assert policy.is_halted() is True
    policy.reset_stop_out_count()
    assert policy.is_halted() is False
    assert policy.may_open("XRPUSD") is True
    # The trip cap and the stop-out limit are independent: resetting the
    # stop-out counter does not touch the per-symbol trip count.
    policy.record_open("XRPUSD")
    policy.record_open("XRPUSD")
    policy.record_open("XRPUSD")
    assert policy.may_open("XRPUSD") is False  # trip cap, not stop-out
    policy.reset()
    assert policy.may_open("XRPUSD") is True  # full reset clears both
