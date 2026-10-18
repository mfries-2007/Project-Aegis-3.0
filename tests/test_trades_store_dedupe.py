"""The trades-store dedupe rule: identity, not prices.

Written after a first attempt got this wrong. On 2026-10-12 the
reconciler keyed duplicates on (symbol, side, entry, exit_price) and
deleted 9 rows. Only ONE of the 9 was justified; the other 8 were
restored from data/aegis.db.bak_20261012_223614.

The two rows that prove the point, both from the live store:

    ids 128/129   XRPUSD 1.4243 -> 1.4139571428571427
        opened_at identical to the microsecond
        (2026-10-11T22:26:23.783954) and the TradeLogger feed records
        both closes under ONE signal_id.  --> ONE trade, closed twice.

    ids 130/131   XRPUSD 1.4186 -> 1.4112785714285714
        opened_at 8.0 seconds apart, two different signal ids.
        --> TWO trades that happened to enter and stop out at the same
        prices. Deleting one erases a real loss.

So the rule under test is: a duplicate is proved by the POSITION's
identity, and a price collision alone is reported, never deleted.
"""

from __future__ import annotations

import sqlite3

from storage.database.trade_database import TradeDatabase
from tools.reconcile_trades_db import dedupe_recloses


def make_store(tmp_path, rows):
    """A real trades table (create + migrate) holding `rows`."""
    db = TradeDatabase(db_path=tmp_path / "aegis.db")
    columns = [
        row[1] for row in db.connection.execute("PRAGMA table_info(trades)")
    ]
    for row in rows:
        db.connection.execute(
            "INSERT INTO trades (%s) VALUES (%s)"
            % (",".join(columns), ",".join("?" * len(columns))),
            [row.get(column) for column in columns],
        )
    db.connection.commit()
    return db.connection


def closed(trade_id, **overrides):
    row = {
        "id": trade_id,
        "symbol": "XRPUSD",
        "side": "BUY",
        "entry": 1.4186,
        "stop_loss": 1.4112785714285714,
        "take_profit": 1.44,
        "exit_price": 1.4112785714285714,
        "pnl": -0.05,
        "quantity": 2.0,
        "result": "LOSS",
        "reason": "STOP LOSS",
        "timestamp": "2026-10-12T13:56:43",
    }
    row.update(overrides)
    return row


def test_a_position_closed_twice_is_collapsed_to_one_trade(tmp_path):
    """One opened_at, two closes -> one row, and the FIRST close survives."""
    conn = make_store(
        tmp_path,
        [
            closed(
                1,
                opened_at="2026-10-11T22:26:23.783954",
                closed_at="2026-10-12T08:21:38",
                pnl=-0.01201743,
            ),
            closed(
                2,
                opened_at="2026-10-11T22:26:23.783954",
                closed_at="2026-10-12T08:37:05",
                pnl=-0.01201743,
            ),
        ],
    )

    duplicates, ambiguous = dedupe_recloses(
        conn, archive_path=tmp_path / "archive.jsonl"
    )

    assert duplicates == 1
    assert ambiguous == []
    remaining = conn.execute("SELECT id, closed_at FROM trades").fetchall()
    assert remaining == [(1, "2026-10-12T08:21:38")], "the first close is kept"


def test_two_positions_at_the_same_prices_are_both_kept(tmp_path):
    """THE REGRESSION. Same entry AND exit, different positions.

    This is live store ids 130/131. A price-keyed rule deleted one of
    them, erasing a real loss. Identity keeps both.
    """
    conn = make_store(
        tmp_path,
        [
            closed(
                130,
                opened_at="2026-10-12T10:10:04.199278",
                closed_at="2026-10-12T13:56:43",
            ),
            closed(
                131,
                opened_at="2026-10-12T10:10:12.202556",
                closed_at="2026-10-12T13:58:03",
            ),
        ],
    )

    # The premise this test rests on: the two rows agree on every price
    # the old rule keyed on. If that ever stops being true the test would
    # pass for the wrong reason, so assert it here.
    collisions = conn.execute(
        "SELECT COUNT(*) FROM ("
        "  SELECT DISTINCT symbol, side, entry, exit_price FROM trades"
        ")"
    ).fetchone()[0]
    assert collisions == 1, "the two rows must share entry AND exit price"

    duplicates, ambiguous = dedupe_recloses(
        conn, archive_path=tmp_path / "archive.jsonl"
    )

    assert duplicates == 0
    assert ambiguous == []
    kept = conn.execute("SELECT id FROM trades ORDER BY id").fetchall()
    assert kept == [(130,), (131,)], "both real losses survive"


def test_rows_with_no_open_instant_are_reported_never_deleted(tmp_path):
    """opened_at NULL is no identity, so the cluster is a finding."""
    conn = make_store(
        tmp_path,
        [
            closed(105, symbol="BTCUSD", entry=60000.0, exit_price=60100.0),
            closed(106, symbol="BTCUSD", entry=60000.0, exit_price=60100.0),
            closed(107, symbol="BTCUSD", entry=60000.0, exit_price=60100.0),
        ],
    )

    duplicates, ambiguous = dedupe_recloses(
        conn, archive_path=tmp_path / "archive.jsonl"
    )

    assert duplicates == 0
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 3
    assert len(ambiguous) == 1
    cluster = ambiguous[0]
    assert cluster["ids"] == [105, 106, 107]
    assert cluster["symbol"] == "BTCUSD"
    assert "NOT deleted" in cluster["note"]


def test_a_lone_row_is_neither_deduped_nor_flagged(tmp_path):
    conn = make_store(
        tmp_path,
        [
            closed(1, opened_at="2026-10-12T10:00:00"),
            closed(2, symbol="DOGEUSD", entry=0.2, exit_price=0.21),
        ],
    )

    duplicates, ambiguous = dedupe_recloses(
        conn, archive_path=tmp_path / "archive.jsonl"
    )

    assert (duplicates, ambiguous) == (0, [])
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 2


def test_the_pass_is_idempotent_and_keeps_provenance(tmp_path):
    """Rerunning is a no-op; the archived row says what replaced it."""
    archive = tmp_path / "archive.jsonl"
    conn = make_store(
        tmp_path,
        [
            closed(1, opened_at="2026-10-11T22:26:23", closed_at="10:00:00"),
            closed(2, opened_at="2026-10-11T22:26:23", closed_at="10:10:00"),
        ],
    )

    first = dedupe_recloses(conn, archive_path=archive)
    second = dedupe_recloses(conn, archive_path=archive)

    assert first[0] == 1
    assert second == (0, [])
    lines = [
        line for line in archive.read_text(encoding="utf-8").splitlines() if line
    ]
    assert len(lines) == 1
    assert '"kept_id": 1' in lines[0]
    assert "opened_at" in lines[0]


def test_an_open_row_is_left_alone(tmp_path):
    """Only closed rows are in scope; an open leg is not a duplicate."""
    conn = make_store(
        tmp_path,
        [
            closed(1, opened_at="2026-10-12T10:00:00"),
            {
                "id": 2,
                "symbol": "XRPUSD",
                "side": "BUY",
                "entry": 1.4186,
                "opened_at": "2026-10-12T10:00:00",
                "pnl": None,
                "exit_price": None,
            },
        ],
    )

    duplicates, ambiguous = dedupe_recloses(
        conn, archive_path=tmp_path / "archive.jsonl"
    )

    assert (duplicates, ambiguous) == (0, [])
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 2
