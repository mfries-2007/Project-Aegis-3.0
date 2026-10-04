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
