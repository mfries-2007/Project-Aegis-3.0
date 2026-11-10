"""Real-money trailing: a ratchet, never a chase — and never uncovered.

The three properties that make the live trailing path safe to run
against real funds:

  1. A level only moves when it improves by a FULL tick on the
     improving side, and only then are the venue's two exit legs
     cancelled and re-attached.
  2. When the venue refuses the re-attach, the PREVIOUS levels are put
     straight back — the position returns to the stop it already had
     rather than being left with none.
  3. Only if the restore also fails is the position left uncovered, and
     that case is journaled loudly instead of being swallowed.

Everything venue-facing is a fake; nothing here can send an order. The
journal itself is the production module, redirected into the session
sandbox by tests/conftest.py — which is also what these tests prove,
because the whole point of that redirect is that a test run can never
write a phantom trade into data/live_trades/ again.
"""

from __future__ import annotations

import json

import pytest

from app.services import live_trailing_service as trailing_module
from app.services.live_trailing_service import LiveTrailingService
from config.instruments import tick_size
from execution import live_journal


# ---------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------


class FakeManager:
    """Just the two venue calls the trailing path is allowed to make."""

    def __init__(self, *, fail_attach_times=0):
        self.cancelled = []
        self.attached = []          # (stop, target) per successful attach
        self.fail_attach_times = fail_attach_times

    def cancel_order(self, symbol, order_id, context=None):
        self.cancelled.append(order_id)
        return {"order_id": order_id}

    def attach_protective_exits(
        self,
        symbol,
        entry,
        take_profit_price,
        stop_loss_price,
        lots=1,
        side="BUY",
        context=None,
    ):
        if self.fail_attach_times > 0:
            self.fail_attach_times -= 1
            raise RuntimeError("venue refused the attach")
        self.attached.append((stop_loss_price, take_profit_price))
        index = len(self.attached)
        return {
            "stop_loss": {"order_id": f"stop-{index}"},
            "take_profit": {"order_id": f"target-{index}"},
        }


@pytest.fixture
def journal(monkeypatch, tmp_path):
    """The real journal, writable, in a tree this test owns.

    conftest already points live_journal at the session sandbox; this
    hands the test a clean directory of its own inside it so one test's
    trade cannot be seen by the next.
    """
    root = tmp_path / "live_trades"
    for attr, name in (
        ("JOURNAL_DIR", ""),
        ("TRADES_DIR", "trades"),
        ("INDEX_PATH", "index.jsonl"),
        ("ERRORS_PATH", "errors.log"),
    ):
        monkeypatch.setattr(
            live_journal, attr, root / name if name else root
        )
    live_journal.ensure_folder()
    return live_journal


def _open_trade(journal, **overrides):
    """Write one open DOGEUSD long and return its record."""
    trade = {
        "trade_id": "LIVE-20261029T120000Z-DOGEUSD-BUY-1",
        "status": "open",
        "opened_at_utc": "2026-10-29T12:00:00+00:00",
        "closed_at_utc": None,
        "symbol": "DOGEUSD",
        "trade_mode": "SWING",
        "strategy": "DOGE Order Block",
        "side": "BUY",
        "lots": 1,
        "entry": 0.0780,
        "stop_loss": 0.0772,
        "take_profit": 0.0796,
        "stop_order_id": "stop-old",
        "take_profit_order_id": "target-old",
        "fills": [],
        "exit": None,
        "realized": None,
    }
    trade.update(overrides)
    path = journal.TRADES_DIR / f"{trade['trade_id']}.json"
    path.write_text(json.dumps(trade, indent=2), encoding="utf-8")
    return trade


@pytest.fixture
def service(monkeypatch):
    """A service wired to a fake session, never to the exchange."""
    svc = LiveTrailingService()
    monkeypatch.setattr(svc, "_may_act", lambda: True)
    monkeypatch.setattr(
        svc, "_session", lambda: (FakeManager(), None)
    )
    # _balance() would otherwise reach ExchangeClient.
    monkeypatch.setattr(trailing_module, "_balance", lambda: 0.0)
    return svc


def _wire(svc, manager, price):
    monkey_session = lambda: (manager, lambda _symbol: price)
    svc._session = monkey_session


def _ledger(journal):
    """Every row in the ledger this test owns, parsed."""
    return [
        json.loads(line)
        for line in journal.INDEX_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# ---------------------------------------------------------------------
# 1. A level moves only by a full tick, and only when it improves
# ---------------------------------------------------------------------


def test_a_fresh_runaway_long_ratchets_its_stop_and_replaces_both_legs(
    journal, service
):
    _open_trade(journal)
    tick = tick_size("DOGEUSD")
    assert tick, "the ratchet granularity must be knowable"

    # Price has run well past entry, so the trail has something to say.
    manager = FakeManager()
    _wire(service, manager, price=0.0796)

    moved = service.trail_once()

    assert len(moved) == 1, "one open trade, one move"
    # BOTH old legs were cancelled — cancelling one and re-placing would
    # stack a second exit set on one position (a double-exit).
    assert sorted(manager.cancelled) == ["stop-old", "target-old"]
    assert len(manager.attached) == 1

    new_stop, new_target = manager.attached[0]
    trade = json.loads(
        (journal.TRADES_DIR / "LIVE-20261029T120000Z-DOGEUSD-BUY-1.json")
        .read_text(encoding="utf-8")
    )
    # Improving direction only: a BUY's stop and target may only rise.
    assert new_stop > 0.0772
    assert new_target >= 0.0796
    # The venue returned FRESH ids — reusing stop-old would name an order
    # the venue has already forgotten.
    assert trade["stop_order_id"] == "stop-1"
    assert trade["take_profit_order_id"] == "target-1"
    # The anchor is written once and never drifts with the ratchet.
    assert trade["initial_stop_loss"] == 0.0772
    assert trade["trails"], "every move must be visible on the record"

    # ...and the ledger carries the move next to the OPEN it belongs to.
    assert [r["event"] for r in _ledger(journal)] == ["TRAIL"]


def test_a_second_pass_at_the_same_price_makes_no_venue_call(
    journal, service
):
    """No churn: once the stop sits at the trail level, re-reading the
    same price must not cancel and re-place again every 15 seconds —
    each of those is a window in which a failure can uncover the
    position, so paying two of them for nothing is a real cost."""
    _open_trade(journal)
    manager = FakeManager()
    _wire(service, manager, price=0.0796)

    assert len(service.trail_once()) == 1
    cancels_after_first = len(manager.cancelled)

    assert service.trail_once() == []
    assert len(manager.cancelled) == cancels_after_first
    assert len(manager.attached) == 1


def test_a_retracing_price_never_moves_the_stop_down(journal, service):
    """The one thing a trailing stop must never do is push its stop
    further from price; trail_stop can propose a worse level (its
    validity clamp), so improvement is decided here, by a full tick."""
    _open_trade(journal)
    manager = FakeManager()
    # Below the stop: the trail has nothing improving to say.
    _wire(service, manager, price=0.0770)

    assert service.trail_once() == []
    assert manager.cancelled == []


# ---------------------------------------------------------------------
# 2. A refused re-attach restores the stop that was already there
# ---------------------------------------------------------------------


def test_a_refused_attach_puts_the_previous_stop_straight_back(
    journal, service
):
    _open_trade(journal)
    manager = FakeManager(fail_attach_times=1)
    _wire(service, manager, price=0.0796)

    moved = service.trail_once()

    # The move itself did not land...
    assert moved == []
    # ...but the position is covered again at the levels it had.
    assert manager.attached == [(0.0772, 0.0796)]
    trade = json.loads(
        (journal.TRADES_DIR / "LIVE-20261029T120000Z-DOGEUSD-BUY-1.json")
        .read_text(encoding="utf-8")
    )
    assert trade["status"] == "open"
    assert trade["stop_loss"] == 0.0772

    rows = _ledger(journal)
    # record_note() writes the tag into `note`; `event` stays "NOTE".
    assert any(r.get("note") == "TRAIL_RESTORED" for r in rows)


def test_when_even_the_restore_fails_the_gap_is_journaled_loudly(
    journal, service
):
    """The uncovered window is the one outcome that must never be
    silent: an operator has to be able to read it off the ledger."""
    _open_trade(journal)
    manager = FakeManager(fail_attach_times=2)
    _wire(service, manager, price=0.0796)

    assert service.trail_once() == []

    failed = [r for r in _ledger(journal) if r.get("note") == "TRAIL_FAILED"]
    assert len(failed) == 1
    assert "UNCOVERED" in failed[0]["detail"]["action"]


# ---------------------------------------------------------------------
# 3. The service never widens its own reach
# ---------------------------------------------------------------------


def test_the_switch_is_on_by_default_and_can_be_opted_out(monkeypatch):
    svc = LiveTrailingService()
    assert svc.enabled() is True          # protection defaults to ON
    monkeypatch.setenv(trailing_module.TRAILING_ENV, "0")
    assert svc.enabled() is False
    assert svc.trail_once() == []         # disabled means no venue call


def test_a_pass_with_no_open_trades_makes_no_venue_call(journal, service):
    manager = FakeManager()
    _wire(service, manager, price=0.0796)

    assert service.trail_once() == []
    assert manager.cancelled == []
    assert manager.attached == []


def test_the_quarantine_keeps_test_trades_out_of_the_production_journal():
    """The defect these tests inherit: tests/test_manual_live_order_
    service.py ran the real place_manual_live_order and left three
    imaginary trades open in data/live_trades/, which
    live_autopilot._open_live_trade() then read as real and refused
    every candidate for the rest of the session.

    conftest redirects live_journal into the sandbox; this pins that the
    redirect actually landed on all four path constants.
    """
    from core.paths import PROJECT_ROOT

    production = PROJECT_ROOT / "data" / "live_trades"
    assert live_journal.JOURNAL_DIR != production
    assert live_journal.TRADES_DIR != production / "trades"
    assert live_journal.INDEX_PATH != production / "index.jsonl"
    assert str(production) not in str(live_journal.INDEX_PATH)
