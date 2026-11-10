"""Fail-closed manual live order execution tests; all venue calls are faked."""

from types import SimpleNamespace

import pytest

from app.services.execution_safety_service import ExecutionSafetyService
from execution.live_scope import LiveScopeRefused, ticket_phrase


class FakeClient:
    def get_balances(self):
        return {"result": [{"asset_symbol": "USDT", "available_balance": 100.0}]}


class FakeGate:
    def __init__(self):
        self.refreshed = False

    def load_state_from_balance(self, source):
        self.balance = source()

    def attach_position_source(self, source):
        self.position_source = source

    def refresh_positions(self):
        self.refreshed = True
        return True


class FakeManager:
    def __init__(self, *, bracket_error=None):
        self.environment = SimpleNamespace(is_live=True)
        self.client = FakeClient()
        self.bracket_error = bracket_error
        self.entry_calls = []
        self.bracket_calls = []
        self.flatten_calls = []

    def attach_risk_gate(self, gate):
        self.risk_gate = gate

    def place_market_order(self, *args, **kwargs):
        self.entry_calls.append((args, kwargs))
        return {"order_id": "entry-1"}

    def attach_protective_exits(self, *args, **kwargs):
        self.bracket_calls.append((args, kwargs))
        if self.bracket_error:
            raise self.bracket_error
        return {
            "take_profit": {"order_id": "target-1"},
            "stop_loss": {"order_id": "stop-1"},
        }

    def close_position_market(self, *args, **kwargs):
        self.flatten_calls.append((args, kwargs))
        return {"order_id": "flat-1"}


def _ticket(symbol="DOGEUSD"):
    ticket = {
        "symbol": symbol,
        "side": "BUY",
        "lots": 1,
        "entry": 0.13006,
        "stop_loss": 0.12967,
        "take_profit": 0.13119,
        "trade_mode": "SWING",
        "strategy": f"{symbol[:-3]} Order Block",
    }
    phrase = ticket_phrase(
        ticket["symbol"], ticket["side"], ticket["lots"],
        ticket["entry"], ticket["stop_loss"], ticket["take_profit"],
    )
    return ticket, phrase


def _service(monkeypatch, manager):
    service = ExecutionSafetyService()
    service.set_manager(manager)
    monkeypatch.setattr(service, "is_armed", lambda: True)
    monkeypatch.setattr(service, "is_engaged", lambda: False)
    import execution.live_state as live_state
    import execution.risk_gate as risk_gate
    import execution.event_journal as event_journal

    monkeypatch.setattr(live_state, "open_positions_reader", lambda _client: lambda: [])
    monkeypatch.setattr(risk_gate, "RiskGate", FakeGate)
    monkeypatch.setattr(event_journal, "append_event", lambda *_a, **_k: None)
    return service


def test_an_out_of_scope_opening_is_refused_at_service_boundary(monkeypatch):
    """The service boundary refuses exactly what the scope refuses.

    2026-10-27 sign-off 5d opened XRPUSD's FROZEN SWING cell, so XRP in
    SWING no longer reaches here. The refusal is pinned on cells that
    stay out: BTCUSD (never in scope) and XRPUSD in SCALP (its SCALP
    cell was never frozen). See docs/GO_LIVE_2026_10_31.md.
    """
    manager = FakeManager()
    service = _service(monkeypatch, manager)

    for symbol, mode in (("BTCUSD", "SWING"), ("XRPUSD", "SCALP")):
        ticket, phrase = _ticket(symbol)
        ticket["trade_mode"] = mode
        with pytest.raises(LiveScopeRefused, match="scope"):
            service.place_manual_live_order(
                ticket, phrase, quote_reader=lambda _symbol: 0.13006
            )
        assert manager.entry_calls == [], (symbol, mode)


def test_live_order_checks_one_tick_and_places_bracket(monkeypatch):
    from app.services.active_wallet_service import active_wallet_service

    monkeypatch.setattr(
        active_wallet_service, "effective_balance", lambda _balance: 40.0
    )
    manager = FakeManager()
    service = _service(monkeypatch, manager)
    ticket, phrase = _ticket()
    result = service.place_manual_live_order(
        ticket, phrase, quote_reader=lambda _symbol: 0.130061
    )
    assert result["entry"]["order_id"] == "entry-1"
    assert result["bracket"]["stop_loss"]["order_id"] == "stop-1"
    assert manager.risk_gate.refreshed
    assert manager.risk_gate.balance == pytest.approx(40.0)
    assert result["balance_before"] == pytest.approx(100.0)
    assert result["approved_balance"] == pytest.approx(40.0)
    assert len(manager.entry_calls) == 1
    assert len(manager.bracket_calls) == 1


def test_live_order_refuses_missing_approved_balance(monkeypatch):
    from app.services.active_wallet_service import active_wallet_service

    monkeypatch.setattr(
        active_wallet_service, "effective_balance", lambda _balance: 0.0
    )
    manager = FakeManager()
    service = _service(monkeypatch, manager)
    ticket, phrase = _ticket()

    with pytest.raises(RuntimeError, match="Approved trading allocation"):
        service.place_manual_live_order(
            ticket, phrase, quote_reader=lambda _symbol: 0.13006
        )
    assert manager.entry_calls == []


def test_live_order_refuses_quote_more_than_one_tick_away(monkeypatch):
    manager = FakeManager()
    service = _service(monkeypatch, manager)
    ticket, phrase = _ticket()
    with pytest.raises(ValueError, match="one venue tick"):
        service.place_manual_live_order(
            ticket, phrase, quote_reader=lambda _symbol: 0.130063
        )
    assert manager.entry_calls == []


def test_bracket_failure_triggers_flatten_and_reports_it(monkeypatch):
    manager = FakeManager(bracket_error=RuntimeError("stop rejected"))
    service = _service(monkeypatch, manager)
    ticket, phrase = _ticket()
    with pytest.raises(RuntimeError, match="reduce-only flatten was sent"):
        service.place_manual_live_order(
            ticket, phrase, quote_reader=lambda _symbol: 0.13006
        )
    assert len(manager.entry_calls) == 1
    assert len(manager.flatten_calls) == 1
