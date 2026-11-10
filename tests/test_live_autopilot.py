"""Unattended live autopilot (operator amendment 5b, 2026-10-29).

THE REGRESSION THIS PINS
------------------------
The autopilot is the one component allowed to place a real-money order
without a human typing the confirmation phrase. Everything it removes
has to be re-proven somewhere, so these tests hold the shape of that
trade:

1. it is OFF by default and OFF in every fresh session - no file, no
   env var, no persisted flag restores it (fail-safe polarity);
2. it refuses to switch on unless the layer is armed, live, and the
   kill switch is clear;
3. an out-of-scope candidate never reaches an order attempt;
4. the phrase it submits is EXACTLY `live_scope.ticket_phrase` for its
   own ticket, so `LiveOpeningAuthorization.enforce` still validates
   every number - the autopilot types the phrase, it does not bypass
   the check the phrase performs;
5. it disables itself the moment the layer disarms or the kill switch
   engages, and it halts after 3 consecutive losses or a 5% daily loss.

Nothing here sends an order: `place_manual_live_order` is stubbed, and
the real one is covered by tests/test_manual_live_order_service.py.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.services import live_autopilot_service as ap_module
from app.services.live_autopilot_service import LiveAutopilotService

READY_PAYLOAD = {
    "symbol": "XRPUSD",
    "trade_mode": "SWING",
    "strategy": "XRP Order Block",
    "side": "BUY",
    "entry": 1.3200,
    "stop_loss": 1.3000,
    "take_profit": 1.3600,
    "confidence": 84,
    "valid": True,
    "execution_ready": True,
}


class StubSafety:
    """Stand-in for ExecutionSafetyService: records the order attempt."""

    def __init__(self, *, armed=True, engaged=False, lots=3):
        self.armed = armed
        self.engaged = engaged
        self.lots = lots
        self.orders = []
        self.scope = (True, "")

    def is_armed(self):
        return self.armed

    def is_engaged(self):
        return self.engaged

    def live_order_scope(self, symbol, mode, strategy):
        if self.scope[0]:
            return (True, "")
        return (False, "outside the approved live-opening scope")

    def live_order_lots(self, symbol, entry, stop_loss):
        return self.lots

    def live_order_phrase(self, ticket):
        from execution.live_scope import ticket_phrase

        return ticket_phrase(
            ticket["symbol"], ticket["side"], ticket["lots"],
            ticket["entry"], ticket["stop_loss"], ticket["take_profit"],
        )

    def place_manual_live_order(self, ticket, confirmation, *, via=None):
        self.orders.append(
            {"ticket": ticket, "confirmation": confirmation, "via": via}
        )
        return {"audit_error": None}


@pytest.fixture
def safety(monkeypatch):
    """Arm/kill-switch/scope stubbed on the real service singleton.

    The autopilot imports `execution_safety_service` from inside its
    functions, so patching attributes on that instance is what actually
    takes effect.
    """
    from app.services.execution_safety_service import (
        execution_safety_service as real,
    )

    fake = StubSafety()
    monkeypatch.setattr(real, "is_armed", lambda: fake.armed)
    monkeypatch.setattr(real, "is_engaged", lambda: fake.engaged)
    monkeypatch.setattr(
        real, "live_order_scope",
        lambda s, m, st: fake.live_order_scope(s, m, st),
    )
    monkeypatch.setattr(
        real, "live_order_lots",
        lambda s, e, sl: fake.live_order_lots(s, e, sl),
    )
    monkeypatch.setattr(
        real, "live_order_phrase", lambda t: fake.live_order_phrase(t)
    )

    def place(ticket, confirmation, *, quote_reader=None,
               via="terminal_manual_live_order"):
        return fake.place_manual_live_order(
            ticket, confirmation, via=via
        )

    monkeypatch.setattr(real, "place_manual_live_order", place)
    return fake


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    """An empty live ledger the stop rules read, so no test depends on
    whatever the repo's real data folder happens to contain."""
    path = tmp_path / "index.jsonl"
    path.write_text("", encoding="utf-8")
    monkeypatch.setattr(ap_module, "_index_path", lambda: path)
    monkeypatch.setattr(
        LiveAutopilotService, "_open_live_trade", lambda self: False
    )
    return path


def write_close(path, rows):
    with open(path, "a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")


def close_row(net, day=None):
    """A CLOSE row dated `day`, defaulting to TODAY in UTC.

    The default matters: _session_stops() sums only the closes whose
    closed_at starts with the current UTC date when it applies the
    daily loss cap. This helper hard-coded 2026-10-29 (the day it was
    written), so the cap test stopped matching the moment the date
    rolled over and failed on 2026-10-30 for a reason that has nothing
    to do with the gate it pins.
    """
    if day is None:
        day = datetime.now(timezone.utc).date().isoformat()
    return {
        "event": "CLOSE",
        "closed_at": f"{day}T12:00:00+00:00",
        "realized": {"net_pnl": net},
    }


@pytest.fixture(autouse=True)
def live_env(monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")


@pytest.fixture(autouse=True)
def armed(monkeypatch):
    from app.services.execution_safety_service import (
        execution_safety_service as real,
    )

    monkeypatch.setattr(real, "is_armed", lambda: True)
    monkeypatch.setattr(real, "is_engaged", lambda: False)


def enabled_service():
    service = LiveAutopilotService()
    assert "ENABLED" in service.set_enabled(True)
    return service


# ---------------------------------------------------------------------
# Fail-safe polarity: OFF, and nothing persists it
# ---------------------------------------------------------------------


def test_a_fresh_service_starts_disabled():
    assert LiveAutopilotService().is_enabled() is False


def test_tick_is_silent_while_disabled(safety):
    service = LiveAutopilotService()
    assert service.tick(dict(READY_PAYLOAD)) is None
    assert safety.orders == []


def test_the_switch_is_not_persisted_anywhere():
    """A durable enable artefact would keep real money trading
    unattended across restarts - the polarity the go-live doc
    explicitly refuses to build. Every session starts over."""
    import inspect

    source = inspect.getsource(ap_module)
    for banned in ("open(", "write_text", "json.dump", "pickle",
                   "os.environ["):
        assert banned not in source, banned
    assert "in-process only" in source


# ---------------------------------------------------------------------
# The gate on switching on
# ---------------------------------------------------------------------


def test_refuses_to_enable_when_layer_not_armed(safety, monkeypatch):
    safety.armed = False
    service = LiveAutopilotService()
    note = service.set_enabled(True)
    assert "not armed" in note
    assert service.is_enabled() is False


def test_refuses_to_enable_when_kill_switch_engaged(safety, monkeypatch):
    safety.engaged = True
    service = LiveAutopilotService()
    note = service.set_enabled(True)
    assert "kill switch" in note
    assert service.is_enabled() is False


def test_refuses_to_enable_when_env_is_not_live(monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ENV", "testnet")
    service = LiveAutopilotService()
    note = service.set_enabled(True)
    assert "not 'live'" in note
    assert service.is_enabled() is False


# ---------------------------------------------------------------------
# Scope, sizing, levels
# ---------------------------------------------------------------------


def test_out_of_scope_cell_never_reaches_an_order(safety, ledger):
    safety.scope = (False, "outside")
    service = enabled_service()

    note = service.tick(dict(READY_PAYLOAD, strategy="Momentum"))

    assert note["status"] == "refused"
    assert safety.orders == []
    assert "outside live scope" in service.last_action


def test_zero_lots_never_reaches_an_order(safety, ledger):
    safety.lots = 0
    service = enabled_service()

    note = service.tick(dict(READY_PAYLOAD))

    assert note["reason"] == "cannot size one lot"
    assert safety.orders == []


def test_a_rejected_candidate_never_reaches_an_order(safety, ledger):
    service = enabled_service()
    assert service.tick(dict(READY_PAYLOAD, execution_ready=False)) is None
    assert service.tick(dict(READY_PAYLOAD, valid=False)) is None
    assert service.tick(
        dict(READY_PAYLOAD, low_confidence_refused=True)
    ) is None
    assert safety.orders == []


def test_bad_levels_are_refused_before_any_order(safety, ledger):
    service = enabled_service()

    note = service.tick(dict(READY_PAYLOAD, stop_loss=1.40))  # > entry

    assert note is None
    assert "BUY levels" in service.last_action
    assert safety.orders == []


def test_missing_levels_are_refused_before_any_order(safety, ledger):
    service = enabled_service()
    note = service.tick(dict(READY_PAYLOAD, take_profit=None))
    assert note is None
    assert safety.orders == []


# ---------------------------------------------------------------------
# The phrase
# ---------------------------------------------------------------------


def test_it_submits_exactly_the_ticket_phrase(safety, ledger):
    """The autopilot TYPED the phrase; it did not skip the check."""
    service = enabled_service()
    service.tick(dict(READY_PAYLOAD))

    assert len(safety.orders) == 1
    call = safety.orders[0]
    assert call["via"] == "live_autopilot"

    from execution.live_scope import (
        LiveOpeningAuthorization,
        scope_permits,
        ticket_phrase,
    )

    t = call["ticket"]
    assert call["confirmation"] == ticket_phrase(
        t["symbol"], t["side"], t["lots"], t["entry"],
        t["stop_loss"], t["take_profit"],
    )
    assert scope_permits(t["symbol"], t["trade_mode"], t["strategy"])[0]
    auth = LiveOpeningAuthorization.from_ticket(
        symbol=t["symbol"], side=t["side"], lots=t["lots"],
        entry=t["entry"], stop_loss=t["stop_loss"],
        take_profit=t["take_profit"], trade_mode=t["trade_mode"],
        strategy=t["strategy"], confirmation=call["confirmation"],
    )
    auth.enforce(symbol=t["symbol"], side=t["side"], lots=t["lots"],
                 entry=t["entry"], stop_loss=t["stop_loss"])


def test_the_mode_and_strategy_travel_with_the_ticket(safety, ledger):
    service = enabled_service()
    service.tick(dict(READY_PAYLOAD))
    t = safety.orders[0]["ticket"]
    assert t["trade_mode"] == "SWING"
    assert t["strategy"] == "XRP Order Block"
    assert t["lots"] == 3


# ---------------------------------------------------------------------
# Self-disabling
# ---------------------------------------------------------------------


def test_disables_itself_when_the_layer_disarms(safety, ledger, monkeypatch):
    service = enabled_service()
    safety.armed = False

    note = service.tick(dict(READY_PAYLOAD))

    assert note == {"status": "disabled", "reason": "layer disarmed"}
    assert service.is_enabled() is False
    assert safety.orders == []


def test_disables_itself_when_the_kill_switch_engages(safety, ledger):
    service = enabled_service()
    safety.engaged = True

    note = service.tick(dict(READY_PAYLOAD))

    assert note["reason"] == "kill switch engaged"
    assert service.is_enabled() is False
    assert safety.orders == []


def test_leaving_analysis_mode_in_the_toolbar_disables_it(safety):
    """The toolbar action mirrors the service, not the other way
    round: a refused enable must leave the box unticked."""
    service = LiveAutopilotService()
    safety.armed = False
    service.set_enabled(True)  # refused
    assert service.is_enabled() is False


# ---------------------------------------------------------------------
# Session stop rules
# ---------------------------------------------------------------------


def test_three_consecutive_losses_halt(safety, ledger):
    write_close(ledger, [close_row(-0.01), close_row(-0.02),
                         close_row(-0.03)])
    assert LiveAutopilotService()._session_stops() is not None


def test_a_win_resets_the_consecutive_loss_count(safety, ledger):
    write_close(ledger, [close_row(-0.01), close_row(-0.02),
                         close_row(0.50), close_row(-0.03),
                         close_row(-0.04)])
    assert LiveAutopilotService()._session_stops() is None


def test_daily_loss_cap_halts_at_five_percent(safety, ledger, monkeypatch):
    write_close(ledger, [close_row(-0.14)])  # 5% of 2.80
    monkeypatch.setattr(
        LiveAutopilotService, "_balance", staticmethod(lambda: 2.80)
    )
    stops = LiveAutopilotService()._session_stops()
    assert stops is not None and "daily loss cap" in stops


def test_a_shallow_day_does_not_halt(safety, ledger, monkeypatch):
    write_close(ledger, [close_row(-0.01)])
    monkeypatch.setattr(
        LiveAutopilotService, "_balance", staticmethod(lambda: 2.80)
    )
    assert LiveAutopilotService()._session_stops() is None


def test_a_halt_disables_before_it_orders(safety, ledger, monkeypatch):
    monkeypatch.setattr(
        LiveAutopilotService, "_session_stops",
        lambda self: "3 consecutive losing live trades (stop at 3)",
    )
    service = enabled_service()
    note = service.tick(dict(READY_PAYLOAD))
    assert note["status"] == "halted"
    assert service.is_enabled() is False
    assert safety.orders == []


def test_an_open_live_position_blocks_a_second_entry(safety, ledger,
                                                     monkeypatch):
    monkeypatch.setattr(
        LiveAutopilotService, "_open_live_trade", lambda self: True
    )
    service = enabled_service()
    note = service.tick(dict(READY_PAYLOAD))
    assert note["reason"] == "position open"
    assert safety.orders == []
