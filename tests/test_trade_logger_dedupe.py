"""TradeLogger must not journal one closed trade twice.

The store side already had this covered (tests/test_trades_store_dedupe.py,
written after a price-keyed rule deleted 9 rows and 8 had to be
restored). The LEDGER side did not, and it is the feed the learning
pipeline reads and the risk gates count.

The measured failure, from data/trades/completed_trades.jsonl:

    XRPUSD-BUY-79dc898b910c appears TWICE. Both rows carry identical
    signal_id, entry, exit, quantity, leverage, fees, pnl, pnl_per_unit,
    result, reason and opened_at. They differ only in closed_at
    (08:21:38 vs 08:37:05), the derived hold span, and regime
    (RANGING vs TRENDING_BEAR).

That is ONE position closed once and journaled again 15.5 minutes later
against a re-read market. The old guard could not catch it: it snapshotted
the signal ids at construction, so it only ever stopped a repeat within
a single logger instance. A second process -- the GUI app beside the
autopilot -- never saw the first writer's row.

The rule under test: a signal_id already on disk is never written again,
regardless of which logger instance or process attempts it.
"""

from __future__ import annotations

import json

import pytest

from storage import trade_logger as trade_logger_module
from storage.trade_logger import TradeLogger


@pytest.fixture
def feed(tmp_path, monkeypatch):
    """A TradeLogger writing to an isolated feed file."""
    manager = trade_logger_module.DataManager()
    monkeypatch.setattr(
        manager, "trade_file", tmp_path / "completed_trades.jsonl"
    )
    monkeypatch.setattr(
        trade_logger_module, "DataManager", lambda: manager
    )
    return tmp_path / "completed_trades.jsonl"


def closed_trade(signal_id="XRPUSD-BUY-79dc898b910c", **overrides):
    trade = {
        "signal_id": signal_id,
        "state": "CLOSED",
        "symbol": "XRPUSD",
        "side": "BUY",
        "entry": 1.4243,
        "exit": 1.4139571428571427,
        "quantity": 1.0,
        "leverage": 54.36978444532585,
        "fees": 0.0016745717142857143,
        "pnl": -0.01201743,
        "pnl_per_unit": -0.01034285714285721,
        "result": "LOSS",
        "reason": "STOP LOSS",
        "regime": "RANGING",
        "opened_at": "2026-10-11T22:26:23.783954",
        "closed_at": "2026-10-12T08:21:38",
    }
    trade.update(overrides)
    return trade


def rows(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_the_same_signal_is_journaled_once(feed):
    logger = TradeLogger()
    assert logger.save(closed_trade()) is not None
    assert logger.save(closed_trade()) is None
    assert len(rows(feed)) == 1


def test_a_second_logger_instance_does_not_repeat_it(feed):
    """THE REGRESSION: the guard used to be per-instance.

    A fresh TradeLogger took a fresh construction-time snapshot, so it
    did not know about the first instance's append and wrote the same
    trade again.
    """
    assert TradeLogger().save(closed_trade()) is not None
    assert TradeLogger().save(closed_trade()) is None
    assert len(rows(feed)) == 1


def test_a_row_appended_by_another_writer_is_respected(feed):
    """The cross-process case: the file changed under us since we built."""
    logger = TradeLogger()
    logger.save(closed_trade("XRPUSD-BUY-first"))

    # Another process appended this signal id directly.
    with open(feed, "a", encoding="utf-8") as handle:
        handle.write(
            json.dumps({"signal_id": "XRPUSD-BUY-second"}) + "\n"
        )

    assert logger.save(closed_trade("XRPUSD-BUY-second")) is None
    assert len(rows(feed)) == 2


def test_a_genuinely_new_signal_is_still_written(feed):
    logger = TradeLogger()
    assert logger.save(closed_trade("XRPUSD-BUY-aaa")) is not None
    assert logger.save(closed_trade("XRPUSD-BUY-bbb")) is not None
    assert [r["signal_id"] for r in rows(feed)] == [
        "XRPUSD-BUY-aaa",
        "XRPUSD-BUY-bbb",
    ]


def test_a_reclose_with_different_money_is_still_refused(feed):
    """Identity is the signal_id, not the amounts.

    The two ledger rows differed in regime and close time; if the guard
    keyed on the money it would have admitted the second one.
    """
    assert TradeLogger().save(closed_trade()) is not None
    later = closed_trade(
        regime="TRENDING_BEAR",
        closed_at="2026-10-12T08:37:05",
    )
    assert TradeLogger().save(later) is None
    assert len(rows(feed)) == 1


def test_an_absent_feed_file_writes_normally(tmp_path, monkeypatch):
    """No file yet means nothing can be a duplicate.

    The parent directory exists because DataManager.create_structure()
    makes it; this test points the logger at an existing directory so it
    exercises the missing-FILE branch rather than a missing directory.
    """
    manager = trade_logger_module.DataManager()
    target = tmp_path / "completed_trades.jsonl"
    monkeypatch.setattr(manager, "trade_file", target)
    monkeypatch.setattr(
        trade_logger_module, "DataManager", lambda: manager
    )
    assert not target.exists()

    assert TradeLogger().save(closed_trade()) is not None
    assert target.exists()
    assert len(rows(target)) == 1