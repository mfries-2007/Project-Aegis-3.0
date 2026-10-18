"""Tests for the app-facing execution safety service (kill switch UI)."""

import pytest

import execution.safety as safety_module
from app.services import execution_safety_service as service_module
from app.services.execution_safety_service import ExecutionSafetyService


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    """Redirect kill-switch path and arm env; fresh service per test."""
    fake = tmp_path / "KILL_SWITCH"
    monkeypatch.setattr(safety_module, "KILL_SWITCH_PATH", fake)
    monkeypatch.setattr(service_module, "execution_safety_service",
                        ExecutionSafetyService())
    return fake


def test_engage_touches_file_and_reports(isolated):
    service = service_module.execution_safety_service
    note = service.engage_kill_switch(reason="test")
    assert isolated.exists()
    assert "ENGAGED" in note
    assert service.is_engaged() is True


def test_engage_without_arming_skips_cancel_all(isolated):
    service = service_module.execution_safety_service
    note = service.engage_kill_switch(reason="test")
    assert "not attempted" in note
    assert service.is_armed() is False


def test_engage_under_arming_sends_cancel_all(isolated, monkeypatch):
    """Every mapped symbol must be cancelled BY NAME.

    The real signature is cancel_all(self, symbol, context=None). This
    fake used to accept symbol=None, which is precisely why the
    production call `manager.cancel_all()` went unnoticed: the test
    passed while every resting order stayed live on the venue. The fake
    now enforces the real arity.
    """
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = service_module.execution_safety_service
    service.try_arm("test")

    class FakeManager:
        environment = type("E", (), {"env": "testnet"})()

        def __init__(self):
            self.cancel_all_calls = []

        def cancel_all(self, symbol, context=None):
            if symbol is None:
                raise TypeError(
                    "cancel_all() missing required argument: 'symbol'"
                )
            self.cancel_all_calls.append(symbol)

    manager = FakeManager()
    service.set_manager(manager)
    note = service.engage_kill_switch(reason="test")
    assert manager.cancel_all_calls, "no symbol was cancelled"
    assert None not in manager.cancel_all_calls, (
        "cancel_all was called with no symbol, which leaves every "
        "resting order live"
    )
    assert "cancel-all sent" in note
    assert "FAILED" not in note


def test_engage_reports_cancel_all_failure(isolated, monkeypatch):
    """A sweep that fails must say so per symbol, and must not let one
    dead symbol stop the rest."""
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = service_module.execution_safety_service
    service.try_arm("test")

    class ExplodingManager:
        environment = type("E", (), {"env": "testnet"})()

        def __init__(self):
            self.seen = []

        def cancel_all(self, symbol, context=None):
            self.seen.append(symbol)
            if symbol == "BTCUSD":
                raise RuntimeError("network dead")

    manager = ExplodingManager()
    service.set_manager(manager)
    note = service.engage_kill_switch(reason="test")
    assert "FAILED" in note
    assert "network dead" in note
    assert len(manager.seen) > 1, (
        "one failing symbol aborted the sweep; the other symbols were "
        "never attempted"
    )
    assert service.is_engaged() is True  # the file is still written


def test_the_sweep_uses_the_real_symbol_mapping(isolated, monkeypatch):
    """Symbols come from resolve_product_ids, the same mapping the order
    path resolves against, so the sweep cannot drift from what is
    actually tradeable. This drives the real resolver rather than a
    stub, because a stubbed mapping would pass even if the sweep used
    the wrong source."""
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = service_module.execution_safety_service
    service.try_arm("test")

    from execution.order_manager import resolve_product_ids

    expected = sorted(resolve_product_ids("testnet"))

    class Recorder:
        environment = type("E", (), {"env": "testnet"})()

        def __init__(self):
            self.symbols = []

        def cancel_all(self, symbol, context=None):
            self.symbols.append(symbol)

    manager = Recorder()
    service.set_manager(manager)
    service.engage_kill_switch(reason="test")

    assert manager.symbols == expected, (
        f"the sweep cancelled {manager.symbols} but the venue mapping is "
        f"{expected}"
    )
    assert "BTCUSD" in manager.symbols


def test_no_resolved_ids_says_resting_orders_may_survive(
    isolated, monkeypatch
):
    """When the mapping is empty the sweep must say RESTING ORDERS MAY
    STILL BE LIVE rather than reporting success. Silently cancelling
    nothing is the dangerous outcome.

    resolve_product_ids falls back to defaults for an unrecognised env,
    so the empty case is provoked by patching the resolver itself --
    which is also the only way to test the branch without shipping a
    broken symbol map.
    """
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = service_module.execution_safety_service
    service.try_arm("test")

    import execution.order_manager as om

    monkeypatch.setattr(om, "resolve_product_ids", lambda env: {})

    class Empty:
        environment = type("E", (), {"env": "testnet"})()

        def cancel_all(self, symbol, context=None):  # pragma: no cover
            raise AssertionError("nothing should be cancelled")

    service.set_manager(Empty())
    note = service.engage_kill_switch(reason="test")
    assert "RESTING ORDERS MAY STILL BE LIVE" in note
    assert service.is_engaged() is True


def test_the_sweep_finishes_by_cancelling_what_is_still_open_by_id(
    isolated, monkeypatch
):
    """MEASURED 2026-10-16 on the venue: `cancel_all(symbol)` answers
    success and cancels NOTHING, so a sweep that stops there reports
    success while the operator's orders are still live. This drives the
    second pass -- one order reported open, cancelled by id -- and
    asserts the note carries the venue's own re-read."""
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = service_module.execution_safety_service
    service.try_arm("test")

    class FakeClient:
        def __init__(self):
            self.open = [{"id": 2175540201, "product_symbol": "XRPUSD"}]

        def get(self, path, params=None):
            return {"success": True, "result": list(self.open)}

    class Manager:
        environment = type("E", (), {"env": "testnet"})()

        def __init__(self):
            self.cancel_all_calls = []
            self.cancelled = []
            self.client = FakeClient()

        def cancel_all(self, symbol, context=None):
            self.cancel_all_calls.append(symbol)

        def cancel_order(self, symbol, order_id):
            self.cancelled.append((symbol, order_id))
            self.client.open = []  # the venue drops it

    manager = Manager()
    service.set_manager(manager)
    note = service.engage_kill_switch(reason="test")

    assert manager.cancel_all_calls, "the symbol sweep still runs first"
    assert manager.cancelled == [("XRPUSD", 2175540201)]
    assert "still-open order(s) by id" in note
    assert "venue now reports 0 open" in note
    assert "FAILED" not in note


def test_arm_refused_without_env(isolated, monkeypatch):
    monkeypatch.delenv("AEGIS_EXEC_ARMED", raising=False)
    service = service_module.execution_safety_service
    ok, message = service.try_arm("no env")
    assert ok is False
    assert "AEGIS_EXEC_ARMED" in message


def test_status_note_after_engage(isolated):
    service = service_module.execution_safety_service
    service.engage_kill_switch(reason="test")
    assert "KILL_SWITCH" in service.status_note()


# ---------------------------------------------------------------------
# The advisory fee feed
# ---------------------------------------------------------------------
# `realised_fee_capture` must never break a trade that already happened,
# so it swallows. It must NOT swallow SILENTLY, and until 2026-10-05 it
# did: when `realised_fees.capture` grew its `provenance` parameter this
# call site kept passing it and raised TypeError, the bare except ate
# it, and the journal simply stopped growing. The tests that guard this
# failed with `KeyError: 'fills'` -- which reads as "capture was never
# called", when in fact it was called, it raised, and the row was lost.
#
# The measured fee tier is DERIVED from this journal, so a feed that dies
# quietly is how a configured rate starts disagreeing with the exchange
# with no evidence of when it stopped being true.


def _broken_capture(*args, **kwargs):
    raise TypeError(
        "capture() got an unexpected keyword argument 'provenance'"
    )


def test_fee_capture_failure_is_logged_not_swallowed_silently(
    isolated, monkeypatch, caplog
):
    """The load-bearing assertion: the failure is OBSERVABLE."""
    import execution.realised_fees as realised_fees

    monkeypatch.setattr(realised_fees, "capture", _broken_capture)
    service = service_module.execution_safety_service

    with caplog.at_level("WARNING"):
        result = service.realised_fee_capture(
            leg="entry", symbol="BTCUSD", price=64000.0, size=1.0,
            commission=37.76, commission_currency="USD",
            role="taker", lot_size=0.001, position_id="p1",
        )

    # The never-raise contract is PRESERVED: the trade is not failed.
    assert result is None

    # And the death is reported. Without this, a signature drift is
    # indistinguishable from a quiet feed.
    warnings = [
        record for record in caplog.records
        if record.levelname == "WARNING"
    ]
    assert warnings, (
        "realised_fee_capture swallowed the failure with no log line; a "
        "dead advisory fee feed must announce itself"
    )
    message = warnings[0].getMessage()
    assert "BTCUSD" in message
    assert "TypeError" in message
    assert "realised-fee journal" in message


def test_fee_capture_does_not_log_when_it_succeeds(
    isolated, monkeypatch, caplog
):
    """The other direction, and the one a naive fix breaks.

    Logging unconditionally would train everyone to ignore the warning,
    which is the same failure as never logging.
    """
    import execution.realised_fees as realised_fees

    seen = {}

    def good_capture(fills, symbol, lot_size, leg, path=None,
                     provenance=None):
        seen.update(fills=fills, symbol=symbol, leg=leg,
                    provenance=provenance)
        return {"time": "t", "symbol": symbol, "leg": leg}

    monkeypatch.setattr(realised_fees, "capture", good_capture)
    service = service_module.execution_safety_service

    with caplog.at_level("WARNING"):
        result = service.realised_fee_capture(
            leg="entry", symbol="BTCUSD", price=64000.0, size=1.0,
            commission=37.76, commission_currency="USD",
            role="taker", lot_size=0.001, position_id="p1",
        )

    assert result is not None
    assert seen["symbol"] == "BTCUSD"
    assert seen["provenance"] == service_module.PAPER_PROVENANCE
    assert [
        record for record in caplog.records
        if record.levelname == "WARNING"
    ] == []


def test_fee_capture_converts_base_units_to_contracts(
    isolated, monkeypatch
):
    """1 BTC must not be measured as 0.001 BTC of notional.

    Paper reports size in base units; venue fills report contracts. The
    conversion lives here, once, and this pins that it still runs --
    it is the other half of what this path is responsible for.
    """
    import execution.realised_fees as realised_fees

    seen = {}

    def good_capture(fills, symbol, lot_size, leg, path=None,
                     provenance=None):
        seen.update(fills=list(fills), lot_size=lot_size)
        return {"ok": True}

    monkeypatch.setattr(realised_fees, "capture", good_capture)
    service = service_module.execution_safety_service

    service.realised_fee_capture(
        leg="entry", symbol="BTCUSD", price=64000.0, size=1.0,
        commission=37.76, commission_currency="USD",
        role="taker", lot_size=0.001, position_id="p1",
    )
    assert seen["fills"][0]["size"] == pytest.approx(1000.0)


def test_fee_capture_leaves_size_alone_when_lot_is_zero(
    isolated, monkeypatch
):
    """A zero lot must not divide. Guarded, not raised -- a fill already
    happened and must not be failed by a bad lot_size."""
    import execution.realised_fees as realised_fees

    seen = {}

    def good_capture(fills, symbol, lot_size, leg, path=None,
                     provenance=None):
        seen.update(fills=list(fills))
        return {"ok": True}

    monkeypatch.setattr(realised_fees, "capture", good_capture)
    service = service_module.execution_safety_service

    service.realised_fee_capture(
        leg="entry", symbol="BTCUSD", price=64000.0, size=1.0,
        commission=1.0, commission_currency="USD",
        role="taker", lot_size=0.0, position_id="p1",
    )
    assert seen["fills"][0]["size"] == pytest.approx(1.0)
