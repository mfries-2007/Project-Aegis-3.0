"""Tests for the demo-account automation service (offline paths)."""

import pytest

from app.services import demo_trading_service as module
from app.services.demo_trading_service import DemoTradingService


class FakeManager:
    def __init__(self, position_size=0):
        self.position_size = position_size
        self.market_orders = []
        self.brackets = []
        self._product = 84

    @property
    def client(self):
        return self

    def _product_id(self, symbol):
        return self._product

    def get(self, path, params=None):
        if "positions" in path:
            return {"result": {"size": self.position_size}}
        return {"result": []}

    def place_market_order(self, symbol, side, lots, **kwargs):
        self.market_orders.append((symbol, side, lots, kwargs))
        return {"order_id": 111, "state": "filled"}

    def place_bracket_order(self, symbol, side, lots, **kwargs):
        self.brackets.append((symbol, side, lots, kwargs))
        return {"order_id": 222, "state": "open"}


def make_service(monkeypatch, manager=None, armed=True, engaged=False, tmp_path=None):
    from app.services import execution_safety_service as safety_module

    monkeypatch.setattr(
        safety_module.execution_safety_service, "is_armed", lambda: armed
    )
    monkeypatch.setattr(
        safety_module.execution_safety_service,
        "is_engaged",
        lambda: engaged,
    )
    if tmp_path is not None:
        # Keep test trade records out of the real automation trail.
        monkeypatch.setattr(
            module,
            "DEMO_TRADES_PATH",
            tmp_path / "demo_trades.jsonl",
        )
    service = DemoTradingService()
    if manager:
        service.set_manager(manager)
        monkeypatch.setattr(service, "_get_manager", lambda: manager)
    return service


def test_disabled_by_default_and_silent_tick(monkeypatch):
    service = DemoTradingService()
    assert service.tick({"symbol": "BTCUSD"}) is None


def test_enable_refused_without_arm(monkeypatch):
    service = make_service(monkeypatch, armed=False)
    note = service.set_enabled(True)
    assert "not armed" in note
    assert service.is_enabled() is False


def test_enable_refused_under_kill_switch(monkeypatch):
    service = make_service(monkeypatch, engaged=True)
    note = service.set_enabled(True)
    assert "kill switch" in note
    assert service.is_enabled() is False


def test_tick_disabled_when_layer_disarms_mid_session(monkeypatch):
    service = make_service(monkeypatch, armed=False)
    service._enabled = True  # simulate the toggle before disarm
    result = service.tick({"symbol": "BTCUSD"})
    assert result["status"] == "disabled"
    assert service.is_enabled() is False


def test_session_cap_blocks_trades(monkeypatch, tmp_path):
    service = make_service(
        monkeypatch, manager=FakeManager(), tmp_path=tmp_path
    )
    service._enabled = True
    service._trades_today = module.MAX_TRADES_PER_SESSION
    result = service.tick({"symbol": "BTCUSD", "execution_ready": True})
    assert result["status"] == "skipped"
    assert "cap" in result["reason"]


def test_untracked_position_blocks_entry(monkeypatch, tmp_path):
    service = make_service(
        monkeypatch,
        manager=FakeManager(position_size=100),
        tmp_path=tmp_path,
    )
    service._enabled = True
    result = service.tick(
        {"symbol": "BTCUSD", "execution_ready": True}
    )
    assert result["status"] == "skipped"
    assert "untracked" in result["reason"]


def test_execution_ready_decision_enters_and_brackets(
    monkeypatch, tmp_path
):
    manager = FakeManager(position_size=0)
    service = make_service(
        monkeypatch, manager=manager, tmp_path=tmp_path
    )
    service._enabled = True
    decision = {
        "symbol": "BTCUSD",
        "execution_ready": True,
        "strategy": "Breakout",
        "side": "BUY",
        "entry": 80_000.0,
        "stop_loss": 79_500.0,
        "take_profit": 81_000.0,
    }
    result = service.tick(decision)
    assert result["status"] == "entered"
    assert len(manager.market_orders) == 1
    assert manager.market_orders[0][1] == "BUY"
    # bracket attach follows the entry
    assert len(manager.brackets) == 1
    assert manager.brackets[0][3]["take_profit_price"] == 81_000.0
    assert manager.brackets[0][3]["confirm_bracket"] is True


def test_non_actionable_decision_is_silent(monkeypatch, tmp_path):
    service = make_service(monkeypatch, manager=FakeManager(), tmp_path=tmp_path)
    service._enabled = True
    assert service.tick({"symbol": "BTCUSD"}) is None


def test_decision_without_levels_is_skipped(monkeypatch, tmp_path):
    service = make_service(monkeypatch, manager=FakeManager(), tmp_path=tmp_path)
    service._enabled = True
    result = service.tick(
        {"symbol": "BTCUSD", "execution_ready": True}
    )
    assert result["status"] == "skipped"
    assert "levels" in result["reason"]

def test_a_live_entry_records_decision_to_ack_ms(monkeypatch, tmp_path):
    """The headline latency number must be WRITTEN by the live entry path.

    Every one of the 251 rows in data/execution/demo_latency.jsonl has
    decided_at_epoch_ms null, and therefore decision_to_ack_ms null too.
    That is not a missing measurement on the current code: the engine
    stamps the decision, and the projection and the trace both carry it.
    The journal cannot show it because every row in it predates the fix
    (the last live entry was 2026-10-02T16:13) -- so "it is null in the
    file" proved nothing either way, in both directions.

    So this drives the REAL seam: an engine-shaped decision -> the real
    automation projection -> the real tick -> the real trace and the real
    serialisation, with save() wrapped to a temp journal (the wrapper
    still calls the shipped save, so the record under assertion is
    produced by production code, not by a test double).

    Falsifiable by construction: drop decided_at_epoch_ms anywhere on
    that path and decision_to_ack_ms comes back null.
    """
    import time

    import execution.latency as latency
    from decision.automation_payload import automation_decision

    captured = tmp_path / "latency.jsonl"
    original_save = latency.save

    def capture(trace, path=None):
        return original_save(trace, path=str(captured))

    monkeypatch.setattr(latency, "save", capture)

    manager = FakeManager(position_size=0)
    service = make_service(monkeypatch, manager=manager, tmp_path=tmp_path)
    service._enabled = True

    # The engine's stamp: 250ms before the decision reaches the autopilot.
    decided_at = time.time() * 1000.0 - 250.0
    engine_decision = {
        "symbol": "BTCUSD",
        "strategy": "Breakout",
        "side": "BUY",
        "confidence": 70,
        "leverage": 5,
        "decided_at_epoch_ms": decided_at,
    }
    candidate = {
        "side": "BUY",
        "valid": True,
        "execution_ready": True,
        "entry": 80_000.0,
        "stop_loss": 79_500.0,
        "take_profit": 81_000.0,
    }
    payload = automation_decision(
        {"symbol": "BTCUSD", "timeframe": "1m", "trade_mode": "SCALP"},
        engine_decision,
        candidate,
        80_000.0,
    )

    result = service.tick(payload)
    assert result["status"] == "entered", result

    rows = [
        line
        for line in captured.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 1, f"expected one latency row, got {len(rows)}"
    import json

    row = json.loads(rows[0])
    assert row["decided_at_epoch_ms"] == pytest.approx(decided_at), (
        "the engine's stamp never reached the journal"
    )
    segments = row["latency_ms"]
    headline = segments.get("decision_to_ack_ms")
    assert headline is not None, (
        "decision_to_ack_ms is unwritten again; the venue round trip is "
        "unmeasured, which is what this whole path exists to prevent"
    )
    assert 0 <= headline < 60_000, f"implausible headline: {headline}"
    assert segments.get("decision_to_tick_ms") is not None
    assert segments.get("submit_roundtrip_ms") is not None


def test_a_silent_tick_makes_no_venue_round_trip(monkeypatch, tmp_path):
    """The venue position read is a BLOCKING HTTP call on the autopilot
    thread (exchange/client.py uses timeout=10), and it used to run on
    EVERY tick -- including the ~99.8% whose decision is not actionable.
    One hung venue therefore blocked a tick for ten seconds: the
    10,068ms pretrade_guards_ms outlier in demo_latency.jsonl, mislabelled
    as our own overhead because the read sits between mark_tick() and
    mark_guards_done(). A tick that cannot reach an order must not pay the
    round trip; one that can must still check."""
    reads = []

    class CountingManager(FakeManager):
        def get(self, path, params=None):
            if "positions" in path:
                reads.append(path)
            return super().get(path, params)

    service = make_service(
        monkeypatch, manager=CountingManager(), tmp_path=tmp_path
    )
    service._enabled = True

    # Not actionable and nothing tracked: silent, and no venue call.
    assert service.tick({"symbol": "BTCUSD"}) is None
    assert reads == [], "a non-actionable tick made a venue round trip"

    # Actionable: the pre-trade venue check must still run before an order.
    service.tick(
        {
            "symbol": "BTCUSD",
            "execution_ready": True,
            "entry": 60000.0,
            "stop_loss": 59000.0,
            "take_profit": 62000.0,
        }
    )
    assert reads, "an actionable tick must still check the venue"


def test_gate_position_source_reads_the_endpoint_the_venue_accepts(monkeypatch):
    """The gate's PRODUCTION wiring must read an endpoint Delta answers.

    Bare `/v2/positions` is refused with `400 bad_schema ("one out of
    product_id or underlying_asset_symbol is required")`, measured on
    testnet 2026-10-16. `refresh_positions` keeps the last known list
    when its source raises -- the right fail-closed choice, and the
    reason the defect was invisible: the gate held `open_positions=[]`
    forever while the venue held three legs, so max_notional,
    max_open_positions and correlation_exposure all passed. This drives
    the real shapes end to end: the venue refusing the bare call, the
    margined list answering with every position.
    """
    import exchange.client as exchange_client

    from execution.risk_gate import RiskGate

    class VenueStub:
        def __init__(self):
            self.base_url = ""
            self.api_key = ""
            self.api_secret = ""
            self.paths = []

        def get(self, path, params=None):
            self.paths.append(path)
            if path == "/v2/positions":
                raise RuntimeError(
                    "Delta Exchange HTTP 400: bad_schema, one out of "
                    "product_id or underlying_asset_symbol is required"
                )
            return {
                "success": True,
                "result": [
                    {"product_symbol": "XRPUSD", "size": -2,
                     "entry_price": "1.40"},
                    {"product_symbol": "DOGEUSD", "size": 100,
                     "entry_price": "0.20"},
                ],
            }

    stub = VenueStub()
    monkeypatch.setattr(
        exchange_client, "ExchangeClient", lambda *a, **k: stub
    )

    class ServiceShim:
        # Only the base-URL resolver is reached: the read itself is the
        # real method under test, holding a stub signed client.
        def _testnet_base(self):
            return "https://cdn-ind.testnet.deltaex.org"

    gate = RiskGate()
    gate.load_state_from_balance(lambda: 1000.0)
    gate.attach_position_source(
        DemoTradingService._open_positions_fn(ServiceShim())
    )

    assert gate.refresh_positions() is True
    assert sorted(
        row["symbol"] for row in gate.state.open_positions
    ) == ["DOGEUSD", "XRPUSD"]
    assert stub.paths == ["/v2/positions/margined"], stub.paths
