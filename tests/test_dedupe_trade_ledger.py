"""The repeat-close rule: identity, first close kept.

Mirrors tests/test_trades_store_dedupe.py, which covers the store side.
This covers the TradeLogger feed the learning pipeline reads and the
risk gates count -- the side that had no guard at all.
"""

from __future__ import annotations

from tools.dedupe_trade_ledger import split_repeat_closes


def row(signal_id, closed_at, **extra):
    record = {
        "signal_id": signal_id,
        "symbol": "XRPUSD",
        "side": "BUY",
        "entry": 1.4243,
        "exit": 1.4139571428571427,
        "quantity": 1.0,
        "pnl": -0.01201743,
        "result": "LOSS",
    }
    record.update(closed_at=closed_at, **extra)
    return record


def test_a_repeat_close_is_dropped_and_the_first_kept():
    """The measured pair: one signal id, two closes, identical money."""
    first = row("XRPUSD-BUY-79dc898b910c", "2026-10-12T08:21:38", regime="RANGING")
    second = row(
        "XRPUSD-BUY-79dc898b910c", "2026-10-10T08:37:05", regime="TRENDING_BEAR"
    )

    kept, dropped = split_repeat_closes([first, second])

    assert kept == [first]
    assert dropped == [second]
    assert kept[0]["closed_at"] == "2026-10-12T08:21:38"


def test_two_trades_at_the_same_prices_are_both_kept():
    """THE REGRESSION a price rule would fail.

    ids 130/131 in the store: two real positions, same entry, exit,
    quantity and pnl, opened eight seconds apart under two signal ids.
    Keying on anything but the signal id would delete a real loss.
    """
    a = row("XRPUSD-BUY-aaa", "2026-10-12T13:56:43")
    b = row("XRPUSD-BUY-bbb", "2026-10-12T13:58:03")

    kept, dropped = split_repeat_closes([a, b])

    assert kept == [a, b]
    assert dropped == []


def test_three_closes_of_one_signal_collapse_to_one():
    rows = [row("X", f"2026-10-12T1{i}:00:00") for i in (1, 2, 3)]
    kept, dropped = split_repeat_closes(rows)
    assert len(kept) == 1
    assert kept[0]["closed_at"] == "2026-10-12T11:00:00"
    assert len(dropped) == 2


def test_rows_without_a_signal_id_are_never_collapsed():
    """No identity means no decision to make; keep them all."""
    rows = [
        row(None, "2026-10-12T11:00:00"),
        row(None, "2026-10-12T12:00:00"),
    ]
    kept, dropped = split_repeat_closes(rows)
    assert kept == rows
    assert dropped == []


def test_a_clean_feed_is_left_entirely_alone():
    rows = [row("A", "1"), row("B", "2"), row("C", "3")]
    kept, dropped = split_repeat_closes(rows)
    assert kept == rows
    assert dropped == []


def test_the_pass_is_idempotent():
    rows = [row("X", "1"), row("X", "2"), row("Y", "3")]
    first_kept, first_dropped = split_repeat_closes(rows)
    second_kept, second_dropped = split_repeat_closes(first_kept)
    assert second_dropped == []
    assert second_kept == first_kept
    assert len(first_dropped) == 1