"""Maker rest service (Stage 1): lifecycle through a fake manager.

Covers: feature gate off by default, rest placement with post_only,
fill detection via the recorder, take-if-crossed fallback, timeout
cancel, and the event records each transition writes.
"""

import json

from app.services import maker_rest_service as module
from app.services.maker_rest_service import (
    MAKER_REST_TIMEOUT_TICKS,
    MakerRestService,
)


class FakeManager:
    def __init__(self):
        self.limit_orders = []
        self.cancels = []

    def place_limit_order(self, symbol, side, lots, limit_price, **kwargs):
        self.limit_orders.append(
            (symbol, side, lots, limit_price, kwargs)
        )
        return {"order_id": 777, "state": "open"}

    def cancel_order(self, symbol, order_id):
        self.cancels.append((symbol, order_id))
        return {"state": "cancelled"}


def make_service(monkeypatch, tmp_path, enabled=True, open_position=False):
    import app.services.demo_trading_service as demo_module

    monkeypatch.setenv("AEGIS_MAKER_ENTRY", "1" if enabled else "0")
    # Keep the venue-reconcile watch OUT of the test process. The
    # interval comes from .env (AEGIS_MAKER_RECONCILE_SECONDS), so a
    # configured machine arms a daemon thread at construction that
    # writes a RECONCILE row -- an event with no order_id by design,
    # because it reports venue divergence rather than an order -- and
    # it raced the MAKER_EVENTS_PATH monkeypatch below into the
    # journal under test. That made test_every_recorded_event_names_
    # an_order_id fail intermittently depending on the race. A harness
    # must not start a live writer against the file it is asserting on.
    monkeypatch.setenv(module.RECONCILE_INTERVAL_ENV, "0")
    manager = FakeManager()
    service = MakerRestService()
    monkeypatch.setattr(service, "_get_manager", lambda: manager)
    # Lifecycle tests run with the demo layer armed + enabled; the
    # safety gate itself has its own tests below.
    monkeypatch.setattr(
        service, "_demo_automation_active", lambda: True
    )
    monkeypatch.setattr(
        service, "_position_open", lambda product_id: open_position
    )
    monkeypatch.setattr(service, "_register_fill", lambda s, r: None)
    monkeypatch.setattr(
        module, "MAKER_EVENTS_PATH", tmp_path / "maker_events.jsonl"
    )
    monkeypatch.setattr(
        demo_module, "DEMO_TRADES_PATH", tmp_path / "demo_trades.jsonl"
    )
    return service, manager


def _decision(**overrides):
    decision = {
        "symbol": "BTCUSD",
        "execution_ready": True,
        "strategy": "FVG",
        "side": "BUY",
        "entry": 99_500.0,
        "stop_loss": 99_000.0,
        "take_profit": 101_000.0,
        "price": 99_800.0,
        "maker_entry": {
            "action": "MAKER_REST",
            "post_only": True,
            "limit_price": 99_500.0,
            "reason": "level below price: rest post-only",
        },
    }
    decision.update(overrides)
    return decision


def _events(tmp_path):
    path = tmp_path / "maker_events.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_disabled_without_env_flag(monkeypatch, tmp_path):
    monkeypatch.delenv("AEGIS_MAKER_ENTRY", raising=False)
    assert MakerRestService.enabled() is False
    service, _ = make_service(monkeypatch, tmp_path, enabled=False)
    assert service.on_decision(_decision()) is None
    assert service.resting_state() == {}


def test_taker_verdict_never_rests(monkeypatch, tmp_path):
    service, manager = make_service(monkeypatch, tmp_path)
    decision = _decision(
        maker_entry={"action": "TAKER", "post_only": False,
                     "limit_price": None, "reason": "crossed"},
    )
    assert service.on_decision(decision) is None
    assert manager.limit_orders == []


def test_rest_places_post_only_limit_and_records(monkeypatch, tmp_path):
    service, manager = make_service(monkeypatch, tmp_path)
    note = service.on_decision(_decision())
    assert note == {"status": "resting", "symbol": "BTCUSD"}
    symbol, side, lots, price, kwargs = manager.limit_orders[0]
    assert (symbol, side, lots) == ("BTCUSD", "BUY", 1)
    assert price == 99_500.0
    assert kwargs["post_only"] is True
    placed = _events(tmp_path)
    assert placed[0]["event"] == "REST_PLACED"
    assert placed[0]["post_only"] is True


def test_second_decision_does_not_replace_the_rest(monkeypatch, tmp_path):
    service, manager = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    service.on_decision(
        _decision(maker_entry={"action": "MAKER_REST", "post_only": True,
                               "limit_price": 99_400.0, "reason": "r"})
    )
    assert len(manager.limit_orders) == 1
    assert service.resting_state()["BTCUSD"]["limit_price"] == 99_500.0


def test_fill_detected_via_recorder(monkeypatch, tmp_path):
    service, manager = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    # The fill poll now sees size > 0 on the tracked product.
    monkeypatch.setattr(
        service, "_position_open", lambda symbol: True
    )
    note = service.on_decision(_decision(price=99_500.0))
    assert note == {"status": "filled", "symbol": "BTCUSD"}
    assert service.resting_state() == {}
    events = _events(tmp_path)
    assert events[-1]["event"] == "REST_FILLED"
    assert events[-1]["intended_entry_price"] == 99_500.0


def test_crossed_level_cancels_and_falls_back_to_taker(monkeypatch, tmp_path):
    service, manager = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    # BUY rest at 99_500 with stop 99_000: 0.25R below the level is
    # 99_375. Price there means the level is being violated.
    note = service.on_decision(_decision(price=99_300.0))
    assert note["status"] == "crossed"
    assert note["action"] == "taker_fallback"
    assert manager.cancels == [("BTCUSD", 777)]
    events = _events(tmp_path)
    assert any(e["event"] == "REST_CANCELLED_CROSSED" for e in events)
    assert any(e["event"] == "TAKER_FALLBACK" for e in events)
    assert service.resting_state() == {}


def test_timeout_cancels_without_chasing(monkeypatch, tmp_path):
    service, manager = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    note = None
    for _ in range(MAKER_REST_TIMEOUT_TICKS):
        note = service.on_decision(_decision(price=99_800.0))
    assert note == {"status": "timeout", "symbol": "BTCUSD"}
    assert len(manager.cancels) == 1
    events = _events(tmp_path)
    assert any(e["event"] == "REST_CANCELLED_TIMEOUT" for e in events)
    assert any(e["event"] == "MISSED_OPPORTUNITY" for e in events)


def test_open_position_blocks_a_new_rest(monkeypatch, tmp_path):
    service, manager = make_service(
        monkeypatch, tmp_path, open_position=True
    )
    note = service.on_decision(_decision())
    assert note == {"status": "skipped", "reason": "position open"}
    assert manager.limit_orders == []


def test_exception_never_breaks_the_tick(monkeypatch, tmp_path):
    service, manager = make_service(monkeypatch, tmp_path)

    def boom():
        raise RuntimeError("risk gate offline")

    monkeypatch.setattr(service, "_get_manager", boom)
    note = service.on_decision(_decision())
    assert note["status"] == "error"
    assert "risk gate offline" in note["reason"]


def test_disarmed_layer_cancels_live_rests(monkeypatch, tmp_path):
    """Safety: with the demo layer disarmed mid-rest, the rest must be
    cancelled and dropped — never spin out to a timeout."""
    service, manager = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    assert service.resting_state()
    monkeypatch.setattr(service, "_demo_automation_active", lambda: False)
    assert service.on_decision(_decision()) is None
    assert service.resting_state() == {}
    assert manager.cancels == [("BTCUSD", 777)]
    events = _events(tmp_path)
    assert any(e["event"] == "REST_CANCELLED_DISARMED" for e in events)


def test_fill_detection_scopes_to_the_rests_product(monkeypatch, tmp_path):
    """A manual position on any other product must never read as this
    rest's fill (the recorder adopts manual positions too)."""
    import execution.demo_recorder as recorder_module

    service = MakerRestService()  # bare: probe _position_open directly

    class FakeRecorder:
        def __init__(self, tracked):
            self._tracked = tracked

        def tracked_products(self):
            return dict(self._tracked)

    monkeypatch.setattr(
        recorder_module,
        "demo_recorder",
        FakeRecorder(
            {
                1: {"lots": 1.0},
                2: {"lots": 0.0},
            }
        ),
    )
    # Rest's product (2) flat while another product (1) has size:
    # not a fill. Product 2 with size: a fill. No product id: never.
    assert service._position_open(2) is False
    assert service._position_open(1) is True
    assert service._position_open(None) is False


def test_demo_tick_wires_the_service(monkeypatch, tmp_path):
    from app.services.demo_trading_service import DemoTradingService

    service = DemoTradingService()
    service._enabled = False

    calls = []

    class FakeMaker:
        def on_decision(self, decision):
            calls.append(decision)
            return {"status": "resting", "symbol": "BTCUSD"}

    import app.services.demo_trading_service as demo_module

    fake = FakeMaker()
    monkeypatch.setattr(
        demo_module, "maker_rest_service", fake, raising=False
    )
    monkeypatch.setattr(
        "app.services.maker_rest_service.maker_rest_service", fake
    )
    note = service.tick({"symbol": "BTCUSD"})
    assert calls == [{"symbol": "BTCUSD"}]
    assert note == {"status": "resting", "symbol": "BTCUSD"}


def test_terminal_events_carry_order_id_so_outcomes_can_be_paired(
    monkeypatch, tmp_path
):
    """Every terminal event must name the order REST_PLACED recorded.

    tools/maker_fill_report.py pairs outcomes by order_id (see its
    "Pair each REST_PLACED with its outcome by order_id"). If the
    terminal events omit order_id, no placement can EVER be resolved
    and the fill rate reads "0 resolved yet" forever -- which is
    exactly what A1 reported while this was broken.
    """
    service, _manager = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())                       # REST_PLACED
    placed_id = _events(tmp_path)[0]["order_id"]
    assert placed_id is not None

    events = _events(tmp_path)

    # Filled
    service, _ = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    service._position_open = lambda pid: True
    service.on_decision(_decision())
    events = _events(tmp_path)
    filled = [e for e in events if e["event"] == "REST_FILLED"]
    assert filled and filled[0]["order_id"] is not None

    # Crossed (+ its TAKER_FALLBACK)
    service, _ = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    service.on_decision(
        _decision(price=98_000.0, stop_loss=99_000.0)
    )
    events = _events(tmp_path)
    crossed = [e for e in events if e["event"] == "REST_CANCELLED_CROSSED"]
    fallback = [e for e in events if e["event"] == "TAKER_FALLBACK"]
    assert crossed and crossed[0]["order_id"] is not None
    assert fallback and fallback[0]["order_id"] is not None
    assert crossed[0]["order_id"] == fallback[0]["order_id"]

    # Timed out (+ its MISSED_OPPORTUNITY)
    service, _ = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())
    for _ in range(MAKER_REST_TIMEOUT_TICKS + 1):
        service.on_decision(_decision(price=99_800.0))
    events = _events(tmp_path)
    timed_out = [e for e in events if e["event"] == "REST_CANCELLED_TIMEOUT"]
    missed = [e for e in events if e["event"] == "MISSED_OPPORTUNITY"]
    assert timed_out and timed_out[0]["order_id"] is not None
    assert missed and missed[0]["order_id"] is not None


def test_every_recorded_event_names_an_order_id(monkeypatch, tmp_path):
    """Blanket guard: no event may be emitted without an order_id."""
    service, _ = make_service(monkeypatch, tmp_path)
    service.on_decision(_decision())                        # placed
    service.on_decision(
        _decision(price=98_000.0, stop_loss=99_000.0)      # crossed+fallback
    )
    service.on_decision(_decision())
    for _ in range(MAKER_REST_TIMEOUT_TICKS + 1):
        service.on_decision(_decision(price=99_800.0))     # timeout+missed
    events = _events(tmp_path)
    assert events
    missing = [e["event"] for e in events if e.get("order_id") is None]
    assert not missing, f"events emitted without order_id: {missing}"


# ---------------------------------------------------------------
# Venue reconciliation (report-only; the half replay cannot do)
# ---------------------------------------------------------------


def _fake_reconcile(monkeypatch, report):
    import app.services.demo_trading_service as demo_module
    import execution.maker_state as maker_state_module

    monkeypatch.setattr(
        maker_state_module, "reconcile_with_venue",
        lambda rests, client: report,
    )

    class FakeClient:
        api_key = "k"
        api_secret = "s"

    monkeypatch.setattr(
        demo_module.demo_trading_service,
        "testnet_client",
        lambda: FakeClient(),
    )


def test_reconcile_without_credentials_reports_and_changes_nothing(
    monkeypatch, tmp_path,
):
    service, _ = make_service(monkeypatch, tmp_path)
    service._rests["BTCUSD"] = {
        "symbol": "BTCUSD", "order_id": "1", "side": "BUY",
        "limit_price": 100.0,
    }
    import app.services.demo_trading_service as demo_module

    class NoKeyClient:
        api_key = ""
        api_secret = ""

    monkeypatch.setattr(
        demo_module.demo_trading_service,
        "testnet_client",
        lambda: NoKeyClient(),
    )
    report = service.reconcile()
    assert report["status"] == "no_credentials"
    assert report["reconciled"] is False
    assert report["confirmed_live"] is None
    # The replayed set is untouched.
    assert set(service.resting_state()) == {"BTCUSD"}


def test_reconcile_with_nothing_replayed_says_so(monkeypatch, tmp_path):
    """An empty replay set is a measurement, not a shrug: the venue
    is asked anyway, so an order replay cannot see surfaces as
    venue_only with the count attached. The client is faked to keep
    this offline; the live behaviour is the watch's own probe."""
    import app.services.demo_trading_service as demo_module

    class CredClient:
        api_key = "k"
        api_secret = "s"

        def get_live_orders(self):
            return {"result": [{"id": 4242, "state": "open"}]}

    monkeypatch.setattr(
        demo_module.demo_trading_service,
        "testnet_client",
        lambda: CredClient(),
    )
    service, _ = make_service(monkeypatch, tmp_path)
    report = service.reconcile()
    assert report["status"] == "nothing_replayed"
    assert report["confirmed_live"] is None
    # The divergence replay cannot see, surfaced:
    assert report["venue_open_count"] == 1
    assert report["venue_only"]
    assert report["reconciled"] is True
    assert "1 open order" in report["reason"]
    # And the watch/operator gets it in the journal.
    events = _events(tmp_path)
    reconciles = [e for e in events if e["event"] == "RECONCILE"]
    assert reconciles and reconciles[-1]["venue_open_count"] == 1


def test_reconcile_reports_and_records_without_mutating(
    monkeypatch, tmp_path,
):
    service, _ = make_service(monkeypatch, tmp_path)
    service._rests["BTCUSD"] = {
        "symbol": "BTCUSD", "order_id": "1", "side": "BUY",
        "limit_price": 100.0,
    }
    _fake_reconcile(monkeypatch, {
        "reconciled": True,
        "reason": None,
        "confirmed_live": [dict(service._rests["BTCUSD"])],
        "vanished": [],
        "venue_only": [],
        "venue_open_count": 1,
        "unmatched_venue_rows": 0,
    })
    before = service.resting_state()
    report = service.reconcile()
    assert report["status"] == "reconciled"
    assert report["reconciled"] is True
    assert len(report["confirmed_live"]) == 1
    assert service.resting_state() == before
    # The reconcile itself is journaled, minus the (possibly large)
    # confirmed set.
    events = _events(tmp_path)
    reconciles = [e for e in events if e["event"] == "RECONCILE"]
    assert len(reconciles) == 1
    assert "confirmed_live" not in reconciles[0]


def test_the_rest_level_is_snapped_to_the_symbol_grid(monkeypatch, tmp_path):
    """A maker level derived from structure can land between ticks;
    the venue rejects off-grid prices at placement, which would turn
    a computed rest into a silent missed entry. The service snaps
    the level to the symbol's grid before resting, and the journal
    carries what was actually rested, not what was intended."""
    from config.instruments import get_spec

    service, manager = make_service(monkeypatch, tmp_path)
    tick = get_spec("BTCUSD").tick_size
    off_grid = 99_000 + tick / 3
    service.on_decision(_decision(maker_entry={"action": "MAKER_REST",
                                                 "post_only": True,
                                                 "limit_price": off_grid,
                                                 "reason": "r"}))
    (placed,) = manager.limit_orders
    snapped = placed[3]
    assert snapped != off_grid
    assert abs(snapped % tick) < 1e-9
    assert abs(snapped - off_grid) <= tick / 2 + 1e-9
    events = _events(tmp_path)
    placed_events = [e for e in events if e["event"] == "REST_PLACED"]
    assert placed_events
    assert placed_events[-1]["limit_price"] == snapped


# ---------------------------------------------------------------
# The venue watch: the scheduled, self-checking reconcile.
# ---------------------------------------------------------------


class TestReconcileWatch:
    def test_the_interval_env_is_parsed_or_refused(self, monkeypatch):
        from app.services.maker_rest_service import MakerRestService

        for raw, expected in (
            (None, 0), ("", 0), ("0", 0), ("900", 900),
            (" 60 ", 60), ("garbage", 0), ("-3", 0),
        ):
            if raw is None:
                monkeypatch.delenv("AEGIS_MAKER_RECONCILE_SECONDS", raising=False)
            else:
                monkeypatch.setenv("AEGIS_MAKER_RECONCILE_SECONDS", raw)
            assert MakerRestService._reconcile_watch_interval() == expected, raw

    def test_unscheduled_service_starts_no_watch(self, monkeypatch, tmp_path):
        monkeypatch.delenv("AEGIS_MAKER_RECONCILE_SECONDS", raising=False)
        service, _ = make_service(monkeypatch, tmp_path)
        assert service._reconcile_thread is None

    def test_scheduled_watch_runs_once_then_exits_without_credentials(
        self, monkeypatch, tmp_path,
    ):
        """First pass happens immediately after recovery; a watch
        that cannot ask must not sit spinning for the interval."""
        import app.services.maker_rest_service as ms_module

        calls = []
        monkeypatch.setenv("AEGIS_MAKER_RECONCILE_SECONDS", "3600")
        monkeypatch.setattr(
            ms_module.MakerRestService, "reconcile",
            lambda self: calls.append(1) or {"status": "no_credentials"},
        )
        service = ms_module.MakerRestService()
        assert service._reconcile_thread is not None
        service._reconcile_thread.join(timeout=10)
        assert not service._reconcile_thread.is_alive()
        assert len(calls) == 1

    def test_watch_survives_a_raising_reconcile(self, monkeypatch):
        """A diverging world is when the watch must not die: an
        iteration failure is reported and the next iteration runs."""
        import app.services.maker_rest_service as ms_module

        service = object.__new__(ms_module.MakerRestService)
        outcomes = [RuntimeError("venue unreachable"), {"status": "no_credentials"}]
        seen = []

        def fake():
            seen.append(1)
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(service, "reconcile", fake)
        service._reconcile_watch(0.01)  # direct call, tiny interval
        assert len(seen) == 2

