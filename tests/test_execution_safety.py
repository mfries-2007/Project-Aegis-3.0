"""
Tests for the Phase 11 execution layer.

Covers: the import-hygiene guard (execution stays disconnected from
trade paths), dual-gate arming, the kill switch, order payload
correctness through a fake transport, error mapping, testnet
resolution, and validation failures.
"""

import json

import pytest

import execution.safety as safety_module
from execution import config as exec_config
from execution.config import ExecutionConfigError, resolve_environment
from execution.order_manager import (
    ExecutionError,
    OrderManager,
    OrderRejected,
    map_exchange_error,
    new_client_order_id,
)
from execution.safety import (
    ExecutionBlocked,
    ExecutionSafety,
    KILL_SWITCH_PATH,
)


@pytest.fixture()
def audit_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(safety_module, "EXECUTION_DIR", tmp_path)
    monkeypatch.setattr(safety_module, "AUDIT_PATH", tmp_path / "audit.jsonl")
    monkeypatch.setattr(safety_module, "KILL_SWITCH_PATH", tmp_path / "KILL_SWITCH")
    yield tmp_path


class FakeTransport:
    """Stands in for ExchangeClient; records every request."""

    def __init__(self, response=None, error=None):
        self.calls = []
        self.response = response or {"success": True, "result": {"id": 999, "state": "open"}}
        self.error = error

    def _respond(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.error is not None:
            raise RuntimeError(self.error)
        return self.response

    def get(self, path, params=None):
        return self._respond("GET", path)

    def post(self, path, body=None):
        return self._respond("POST", path, body)

    def _request(self, method, path, body=None):
        return self._respond(method, path, body)


def armed_manager(tmp_path, monkeypatch, transport=None, env="testnet"):
    monkeypatch.setenv("AEGIS_EXEC_ENV", env)
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    if env == "testnet":
        monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
        monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
    # Seed the product-id cache so tests never touch the network: the
    # testnet universe differs from production (84/1699 vs 27/3136).
    import execution.order_manager as order_manager_module

    order_manager_module._product_ids_cache["testnet"] = dict(
        order_manager_module.TESTNET_PRODUCT_IDS
    )
    safety = ExecutionSafety(component="tests")
    safety.arm("test")
    manager = OrderManager(
        safety, env=env, client=transport or FakeTransport()
    )
    from execution.risk_gate import RiskGate

    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    # An empty source, not a missing one: the gate refuses to size an
    # opening order it cannot verify exposure for. These tests are
    # about payload/lot validation, so "no open positions" is the
    # accurate account state here.
    gate.attach_position_source(lambda: [])
    manager.attach_risk_gate(gate)
    return manager


# -------------------------------------------------
# Disconnection guard
# -------------------------------------------------

# The Phase 12 ban is per FILE; one module earns a narrower exemption than
# that. Kept at module scope so a second test can prove the exemption
# covers the import it was written for and nothing else -- an untested
# carve-out is how a guard quietly stops guarding.
_NARROWED_EXECUTION_IMPORTS = {
    "app/services/always_on_scanner.py": (
        r"^\s*from\s+execution\.feed_health\s+import\s+"
    ),
}


def test_execution_layer_is_disconnected_from_trade_paths():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    forbidden = [
        "strategy", "decision", "paper_trading",
        "app", "learning", "backtesting",
    ]
    # The kill-switch service is the sanctioned exception: operator
    # control (touch file + cancel-all), never a trade path. The demo
    # automation service is the second sanctioned exception: the
    # user-gated bridge (ARM + DEMO toggle) from decisions to testnet
    # demo orders (Phase 12 rehearsal scope). The maker rest service
    # (Stage 1 of docs/MAKER_ENTRY_EXPERIMENT.md) is the third: the
    # AEGIS_MAKER_ENTRY-gated post-only rest/replace loop off the demo
    # tick — same dual switch, same order manager, trial-scope only.
    allowed = {
        "app/services/execution_safety_service.py",
        "app/services/demo_trading_service.py",
        "app/services/maker_rest_service.py",
        # The unattended live autopilot (operator amendment 5b,
        # 2026-10-29) is the fourth sanctioned bridge, and for the same
        # reason as the demo service: it is the USER-GATED path from
        # decisions to orders. Its gate is the in-process toggle plus
        # arm() plus kill switch, and it deliberately re-implements no
        # safety check - every one of them lives in
        # place_manual_live_order, which it calls rather than bypasses.
        "app/services/live_autopilot_service.py",
        # The real-money trailing maintainer (operator order,
        # 2026-10-29) is the fifth, and the narrowest of them: it never
        # OPENS anything. It moves two resting exit legs on a position
        # that already exists, only on trades live_journal reports as
        # open, only when requested_env() == "live" and never while the
        # kill switch is engaged. Like live_autopilot it re-implements
        # no check - both calls go through OrderManager, so the risk
        # gate, the arming state and the audit trail apply unchanged.
        "app/services/live_trailing_service.py",
    }
    # Match the execution PACKAGE precisely (word boundaries), so
    # unrelated identifiers like `execution_mode_service` never trip it.
    patterns = [
        re.compile(r"^\s*from\s+execution[\.\s]", re.MULTILINE),
        re.compile(r"^\s*import\s+execution\b", re.MULTILINE),
        re.compile(r"execution\.(order_manager|safety|config)"),
    ]
    # ONE module is exempt from a whole-file ban rather than from the
    # rule: the always-on scanner reads the entry guard's staleness
    # budget, and that constant is owned by execution/feed_health.py --
    # it is policy (a number with the reason it must not be raised),
    # with no client, no order manager and no safety layer in it. The
    # scan loop is the read-only observer this budget exists for, and
    # restating 300 s in the scanner is exactly the drift the feed
    # tests forbid. The exemption is MECHANICAL and covers that import
    # line alone, so the scanner still cannot reach order_manager,
    # safety or config from here.
    narrowed = {
        rel: re.compile(pattern, re.MULTILINE)
        for rel, pattern in _NARROWED_EXECUTION_IMPORTS.items()
    }
    offenders = []
    for folder in forbidden:
        for path in (root / folder).rglob("*.py"):
            if not path.is_file():
                continue  # e.g. decision/signal_scoring.py is a directory
            rel = path.relative_to(root).as_posix()
            if rel in allowed:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            exemption = narrowed.get(rel)
            if exemption is not None:
                text = exemption.sub("", text)
            if any(p.search(text) for p in patterns):
                offenders.append(str(path))
    assert offenders == [], (
        "execution layer must not be imported from trade paths "
        f"(Phase 12 decision): {offenders}"
    )


def test_the_scanner_exemption_covers_only_the_entry_guard_budget():
    """The scanner reads ONE constant from `execution`, and only that.

    Without this, the exemption is machinery nobody exercises: it could
    widen to `execution.order_manager` in one careless edit and the
    disconnection guard would keep passing. The pattern must let the
    feed_health import through and must reject every order-path import.
    """
    import re

    pattern = re.compile(
        _NARROWED_EXECUTION_IMPORTS["app/services/always_on_scanner.py"]
    )

    newline = chr(10)
    allowed = (
        "from execution.feed_health import DEFAULT_MAX_STALE_SECONDS"
        + newline
    )
    assert pattern.search(allowed)

    for forbidden in (
        "from execution.order_manager import OrderManager",
        "from execution.safety import ExecutionSafety",
        "from execution import order_manager",
        "import execution",
    ):
        line = forbidden + newline
        assert pattern.sub("", line) == line, line


# -------------------------------------------------
# Arming + kill switch
# -------------------------------------------------

def test_order_blocked_when_not_armed(audit_dir, monkeypatch):
    monkeypatch.delenv("AEGIS_EXEC_ARMED", raising=False)
    safety = ExecutionSafety()
    with pytest.raises(ExecutionBlocked):
        safety.check_order_allowed("place_limit_order")


def test_arm_requires_env_flag(audit_dir, monkeypatch):
    monkeypatch.delenv("AEGIS_EXEC_ARMED", raising=False)
    with pytest.raises(ExecutionBlocked):
        ExecutionSafety().arm("no env flag")


def test_armed_allows_and_audits(audit_dir, monkeypatch):
    manager = armed_manager(audit_dir, monkeypatch)
    manager.safety.check_order_allowed("place_limit_order")
    audit = (audit_dir / "audit.jsonl").read_text(encoding="utf-8")
    assert '"event": "ALLOWED"' in audit


def test_kill_switch_blocks_everything(audit_dir, monkeypatch):
    kill_path = audit_dir / "KILL_SWITCH"
    kill_path.parent.mkdir(parents=True, exist_ok=True)
    kill_path.write_text("", encoding="utf-8")
    manager = armed_manager(audit_dir, monkeypatch)
    with pytest.raises(ExecutionBlocked, match="Kill switch"):
        manager.safety.check_order_allowed("place_limit_order")


def test_kill_switch_lets_cancels_through_and_nothing_else(
    audit_dir, monkeypatch
):
    """The switch stops NEW risk. Cancelling an order removes risk, and
    it is the one thing the kill path itself has to be able to do: the
    engage path writes the file before it sweeps, so blocking cancels on
    that file made the sweep impossible -- measured 2026-10-16, engaging
    the switch left a live order on the venue. Arming is still required,
    and this asserts both halves so the exemption stays narrow."""
    kill_path = audit_dir / "KILL_SWITCH"
    kill_path.parent.mkdir(parents=True, exist_ok=True)
    kill_path.write_text("", encoding="utf-8")
    manager = armed_manager(audit_dir, monkeypatch)

    for action in ("place_limit_order", "place_market_order",
                   "place_bracket_order", "cancel_everything_else"):
        with pytest.raises(ExecutionBlocked, match="Kill switch"):
            manager.safety.check_order_allowed(action, {"symbol": "XRPUSD"})

    for action in ("cancel_order", "cancel_all"):
        context = manager.safety.check_order_allowed(
            action, {"symbol": "XRPUSD"}
        )
        assert context["kill_switch"] == "present; cancel exempt"

    # ... and an UNARMED process still cannot cancel.
    unarmed = ExecutionSafety(component="unarmed")
    with pytest.raises(ExecutionBlocked, match="not armed"):
        unarmed.check_order_allowed("cancel_all", {"symbol": "XRPUSD"})


# -------------------------------------------------
# Environment resolution
# -------------------------------------------------

def test_env_required(audit_dir, monkeypatch):
    monkeypatch.delenv("AEGIS_EXEC_ENV", raising=False)
    with pytest.raises(ExecutionConfigError):
        resolve_environment()


def test_testnet_base_url_and_credentials(audit_dir, monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ENV", "testnet")
    monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
    monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
    environment = resolve_environment()
    assert environment.base_url == "https://cdn-ind.testnet.deltaex.org"
    assert environment.is_live is False


def test_live_blocked_pending_rollout_gates(audit_dir, monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")
    monkeypatch.setenv("DELTA_API_KEY", "k")
    monkeypatch.setenv("DELTA_API_SECRET", "s")
    # Pin BOTH states explicitly. The shipped default flipped to True on
    # 2026-10-18 (operator §J signature, docs/Phases.md deviation note),
    # so this test no longer derives either half from the default: the
    # closed-gate half pins False, the confirmation half pins True.
    monkeypatch.setattr(exec_config, "LIVE_ALLOWED", False)
    with pytest.raises(ExecutionConfigError, match="not permitted"):
        resolve_environment()
    # Even with LIVE_ALLOWED flipped, confirmation is still required.
    monkeypatch.setattr(exec_config, "LIVE_ALLOWED", True)
    with pytest.raises(ExecutionConfigError, match="I_UNDERSTAND"):
        resolve_environment()


# -------------------------------------------------
# Three-key live activation (checklist item 0.8)
# -------------------------------------------------

# A live order must be impossible when ANY ONE of the three keys is
# missing. The keys, and the layer each one owns:
#   1. exec_config.LIVE_ALLOWED - the code-level rollout gate (owned by
#      config/exec_policy.py; False until the operator's Go/No-Go).
#   2. AEGIS_LIVE_CONFIRM=I_UNDERSTAND - explicit human confirmation, so
#      a stray AEGIS_EXEC_ENV=live can never be enough on its own.
#   3. AEGIS_EXEC_ARMED=1 plus an in-process arm() call - the dual-gate
#      arming that must happen in the live process.
# The per-key tests above each cover one column; this covers the row:
# remove each key in turn from an otherwise-complete set, and prove the
# live order stays blocked at the layer that key owns.


def _all_live_keys_present(monkeypatch):
    """Set every key, so the only difference in each sub-case is the one
    key that gets removed."""
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")
    monkeypatch.setenv("DELTA_API_KEY", "k")
    monkeypatch.setenv("DELTA_API_SECRET", "s")
    monkeypatch.setenv("AEGIS_LIVE_CONFIRM", "I_UNDERSTAND")
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    monkeypatch.setattr(exec_config, "LIVE_ALLOWED", True)


def test_live_order_blocked_with_any_one_key_missing(audit_dir, monkeypatch):
    _all_live_keys_present(monkeypatch)

    # Control: with every key present the environment resolves as live,
    # so each removal below is the ONLY difference.
    environment = resolve_environment()
    assert environment.is_live is True

    # Key 1 removed: the code gate refuses before anything else runs.
    monkeypatch.setattr(exec_config, "LIVE_ALLOWED", False)
    with pytest.raises(ExecutionConfigError, match="not permitted"):
        resolve_environment()
    monkeypatch.setattr(exec_config, "LIVE_ALLOWED", True)

    # Key 2 removed: no explicit human confirmation.
    monkeypatch.delenv("AEGIS_LIVE_CONFIRM", raising=False)
    with pytest.raises(ExecutionConfigError, match="I_UNDERSTAND"):
        resolve_environment()
    monkeypatch.setenv("AEGIS_LIVE_CONFIRM", "I_UNDERSTAND")

    # Key 3 removed: config resolution still succeeds (its keys are
    # intact) but the process is not armed, so the pre-order gate blocks.
    monkeypatch.delenv("AEGIS_EXEC_ARMED", raising=False)
    assert resolve_environment().is_live is True
    safety = ExecutionSafety(component="tests")
    with pytest.raises(ExecutionBlocked, match="not armed"):
        safety.check_order_allowed("place_limit_order")

    # Positive control: restore key 3 AND arm in-process, and the same
    # order is allowed. Without this, a test that always blocks would
    # prove nothing about the keys - it would pass even if the harness
    # were broken. The blocks above must be caused by the missing keys.
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    safety = ExecutionSafety(component="tests")
    safety.arm("three-key control")
    safety.check_order_allowed("place_limit_order")
    audit = (audit_dir / "audit.jsonl").read_text(encoding="utf-8")
    assert '"event": "ALLOWED"' in audit


# -------------------------------------------------
# Order payloads (fake transport)
# -------------------------------------------------

def test_order_without_risk_gate_refused(audit_dir, monkeypatch):
    """Step 6: orders refuse to send unless a risk gate is attached."""
    transport = FakeTransport()
    monkeypatch.setenv("AEGIS_EXEC_ENV", "testnet")
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
    monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
    safety = ExecutionSafety(component="tests")
    safety.arm("test")
    manager = OrderManager(safety, env="testnet", client=transport)
    with pytest.raises(ExecutionError, match="risk gate"):
        manager.place_limit_order(
            "BTCUSD", "BUY", 1, 76000.5,
            entry=76000.5, stop_loss=75000.5,
        )
    assert transport.calls == []  # nothing was sent


def test_limit_order_payload(audit_dir, monkeypatch):
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    result = manager.place_limit_order(
        "BTCUSD", "BUY", 1, 76000.5,
        entry=76000.5, stop_loss=75000.5,
        client_order_id="AEGIS-TEST-1",
    )
    method, path, body = transport.calls[0]
    assert (method, path) == ("POST", "/v2/orders")
    assert body["product_id"] == 84  # testnet BTCUSD perpetual
    assert body["size"] == 1
    assert body["side"] == "buy"
    assert body["order_type"] == "limit_order"
    assert body["limit_price"] == "76000.5"
    assert body["client_order_id"] == "AEGIS-TEST-1"
    assert result["order_id"] == 999


def test_limit_order_generates_client_order_id(audit_dir, monkeypatch):
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    result = manager.place_limit_order(
        "ETHUSD", "SELL", 2, 3000.05,
        entry=3000.05, stop_loss=2990.05,
    )
    body = transport.calls[0][2]
    assert body["product_id"] == 1699  # testnet ETHUSD perpetual
    assert result["client_order_id"].startswith("AEGIS-")
    assert len(result["client_order_id"]) > len("AEGIS-")


def test_bracket_requires_explicit_confirmation(audit_dir, monkeypatch):
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    with pytest.raises(ExecutionError, match="confirm_bracket=True"):
        manager.place_bracket_order(
            "BTCUSD", "BUY", 1, 76000.5, 77000.0, 75000.0
        )
    assert transport.calls == []  # nothing was sent


def test_bracket_payload_when_confirmed(audit_dir, monkeypatch):
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    manager.place_bracket_order(
        "BTCUSD", "BUY", 1, 76000.5, 77000.0, 75000.0,
        confirm_bracket=True,
    )
    # Two REAL reduce-only orders, not one call to /v2/orders/bracket.
    # Measured 2026-10-17: the bracket endpoint answers success with an
    # empty result and leaves nothing resting, so a position "bracketed"
    # through it had no stop at all.
    assert [c[1] for c in transport.calls] == ["/v2/orders", "/v2/orders"]
    tp = transport.calls[0][2]
    sl = transport.calls[1][2]
    assert tp["order_type"] == "limit_order"
    assert tp["limit_price"] == "77000.0"
    assert tp["side"] == "sell" and tp["reduce_only"] is True
    assert sl["order_type"] == "market_order"
    assert sl["stop_order_type"] == "stop_loss_order"
    assert sl["stop_price"] == "75000.0"
    assert sl["side"] == "sell" and sl["reduce_only"] is True
    # Both legs name the product.
    assert {tp["product_id"], sl["product_id"]} == {tp["product_id"]}


def test_a_target_without_a_stop_is_cancelled(audit_dir, monkeypatch):
    """All-or-nothing: if the stop cannot be placed, the resting target is
    cancelled before the error is raised. A position with a target and no
    stop is worse than one with no exits -- it looks protected."""

    class StopRefused(FakeTransport):
        def post(self, path, body=None):
            self.calls.append(("POST", path, body))
            if (body or {}).get("stop_order_type"):
                raise RuntimeError("venue refused the stop")
            return {"success": True, "result": {"id": 5, "state": "open"}}

    transport = StopRefused()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    with pytest.raises((ExecutionError, RuntimeError)):
        manager.place_bracket_order(
            "BTCUSD", "BUY", 1, 76000.5, 77000.0, 75000.0,
            confirm_bracket=True,
        )
    cancels = [c for c in transport.calls
               if c[0] == "DELETE" or "cancel" in str(c[1])]
    assert cancels, "the take-profit was left resting without its stop"


def test_bracket_legs_carry_the_entry_product_id(audit_dir, monkeypatch):
    """Every leg identifies the same product as the entry (P2.1).

    The propagation is per SYMBOL, not the BTC default: this uses
    ETHUSD so a leg that carried a hardcoded id would fail.
    """
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    manager.place_bracket_order(
        "ETHUSD", "BUY", 1, 2672.5, 2700.0, 2640.0,
        confirm_bracket=True,
    )
    eth = 1699  # testnet ETHUSD perpetual
    assert [c[2]["product_id"] for c in transport.calls] == [eth, eth]


def test_a_bracket_attaches_to_a_position_the_cap_already_counts(
    audit_dir, monkeypatch
):
    """A bracket is an ATTACH, not a new position.

    Measured 2026-10-17: with one 1-lot XRPUSD long open and the default
    max_open_positions=1, place_bracket_order was refused
    "risk gate failed: max_open_positions" -- while the venue answers
    the same call without a position with `no_open_position`. The flow
    therefore required exactly the state the cap forbade: a position
    could be opened and then never given its exits. A bracket adds
    exits to the position that already exists, so it is reduce-only in
    gate terms (halt guards still apply).
    """
    transport = FakeTransport(response={"success": True, "result": {}})
    manager = armed_manager(audit_dir, monkeypatch, transport)

    from execution.risk_gate import RiskGate

    gate = RiskGate()  # defaults carry max_open_positions=1
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(
        lambda: [{"symbol": "XRPUSD", "side": "BUY", "quantity": 1.0,
                  "notional": 1.3, "in_cluster": False}]
    )
    manager.attach_risk_gate(gate)

    manager.place_bracket_order(
        "XRPUSD", "BUY", lots=1, limit_price=1.3,
        take_profit_price=1.313, stop_loss_price=1.287,
        confirm_bracket=True,
    )

    assert [c[1] for c in transport.calls] == ["/v2/orders", "/v2/orders"]
    assert all(c[2]["product_id"] == manager._product_id("XRPUSD")
               for c in transport.calls)


def test_a_second_open_position_is_still_refused(audit_dir, monkeypatch):
    """The control for the test above: the same account must still refuse
    a NEW entry, so "bracket is exempt" did not quietly exempt entries."""
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)

    from execution.risk_gate import RiskGate

    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(
        lambda: [{"symbol": "XRPUSD", "side": "BUY", "quantity": 1.0,
                  "notional": 1.3, "in_cluster": False}]
    )
    manager.attach_risk_gate(gate)

    with pytest.raises((OrderRejected, ExecutionError), match="max_open_positions"):
        manager.place_limit_order(
            "XRPUSD", "BUY", lots=1, limit_price=1.3,
            entry=1.3, stop_loss=1.28,
        )
    assert transport.calls == []


def test_bad_tick_size_rejected_before_send(audit_dir, monkeypatch):
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    # The refusal comes from whichever layer sees the off-grid price
    # first: the risk gate ("tick grid", armed when LIVE_ALLOWED is on)
    # or the manager's own _validate_price ("tick size"). Both are
    # ExecutionError and both fire BEFORE send — that is the property.
    with pytest.raises(ExecutionError, match="tick"):
        manager.place_limit_order(
            "BTCUSD", "BUY", 1, 76000.33,
            entry=76000.33, stop_loss=75000.33,
        )
    assert transport.calls == []


def test_zero_lots_rejected(audit_dir, monkeypatch):
    manager = armed_manager(audit_dir, monkeypatch)
    with pytest.raises(ExecutionError, match="lots"):
        manager.place_limit_order(
            "BTCUSD", "BUY", 0, 76000.5,
            entry=76000.5, stop_loss=75000.5,
        )


def test_oversized_lots_refused_by_risk_gate(audit_dir, monkeypatch):
    """Step 6: requested size above the risk-based max is refused."""
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    # $100 risk / 100-point stop -> 0.001 BTC/lot -> 1 lot is 10x the max
    with pytest.raises(ExecutionError, match="exceeds risk-based"):
        manager.place_limit_order(
            "BTCUSD", "BUY", 1000, 76000.5,
            entry=76000.5, stop_loss=75000.5,
        )
    assert transport.calls == []


class _ReadsProgressively(FakeTransport):
    """A fake venue that reports resting orders, then reports again.

    The second read is the point: the sweep must end by asking the venue
    what is left, not by trusting the cancel calls it just sent.
    """

    def __init__(self, surviving=()):
        super().__init__()
        self.reads = 0
        self.surviving = list(surviving)

    def get(self, path, params=None):
        self.calls.append(("GET", path, params))
        self.reads += 1
        result = ([{"id": 11, "state": "open"}, {"id": 12, "state": "pending"}]
                  if self.reads == 1 else self.surviving)
        return {"success": True, "result": result}


def test_cancel_all_sweeps_by_id_and_verifies_at_the_venue(audit_dir, monkeypatch):
    """The panic control cancels BY ID and re-reads the venue.

    Measured 2026-10-17: `DELETE /v2/orders/all` answers
    `{"success": true}` and cancels nothing here -- two reduce-only stops
    survived it and were still `pending`. A cancel-all built on it looked
    like it worked while every order stayed in the book.
    """
    transport = _ReadsProgressively()
    manager = armed_manager(audit_dir, monkeypatch, transport)

    result = manager.cancel_all("ETHUSD")

    assert transport.calls[0] == ("GET", "/v2/orders", {"product_id": 1699})
    cancelled_ids = [c[2]["id"] for c in transport.calls if c[0] == "DELETE"]
    assert cancelled_ids == [11, 12]
    assert result["cancelled"] == [11, 12]
    assert result["remaining"] == []


def test_cancel_all_reports_what_the_venue_kept(audit_dir, monkeypatch):
    """A stubborn order is REPORTED, not swallowed: the caller gets the
    ids that are still open, and the sweep does not raise (it is the
    control an operator presses when things are already wrong)."""
    transport = _ReadsProgressively(surviving=[{"id": 11, "state": "open"}])
    manager = armed_manager(audit_dir, monkeypatch, transport)

    result = manager.cancel_all("ETHUSD")

    assert result["remaining"] == [11]
    assert result["cancelled"] == [11, 12]


# -------------------------------------------------
# Error mapping
# -------------------------------------------------

def test_error_mapping_hints():
    code, hint = map_exchange_error("SignatureExpired: your signature has expired")
    assert "clock" in hint.lower()
    code, hint = map_exchange_error(
        json.dumps({"error": {"code": "unauthorized_api_access"}})
    )
    assert "trading" in hint.lower()  # points at key permissions


def test_exchange_rejection_becomes_order_rejected(audit_dir, monkeypatch):
    transport = FakeTransport(
        error='Delta Exchange HTTP 400: {"error": {"code": "insufficient_margin"}}'
    )
    manager = armed_manager(audit_dir, monkeypatch, transport)
    with pytest.raises(OrderRejected, match="margin"):
        manager.place_limit_order(
            "BTCUSD", "BUY", 1, 76000.5,
            entry=76000.5, stop_loss=75000.5,
        )


# -------------------------------------------------
# Client order IDs
# -------------------------------------------------

def test_client_order_ids_are_unique():
    ids = {new_client_order_id() for _ in range(50)}
    assert len(ids) == 50
    assert all(oid.startswith("AEGIS-") for oid in ids)


def test_post_only_flag_actually_reaches_the_exchange(
    tmp_path, monkeypatch
):
    """A maker rest must be sent post-only, and Delta requires GTC too.

    place_limit_order used to accept post_only/reduce_only/iceberg_qty
    and silently drop all three, under a docstring claiming they were
    "disconnected by construction -- no strategy path imports this".
    That stopped being true once maker_rest_service began resting
    entries with post_only=True.

    The drop was not cosmetic. Without the flag Delta treats a limit
    order as taker-capable, so a "maker rest" can cross the spread and
    fill at the TAKER rate (0.059%/side GST-inclusive) while the
    system books it as a maker entry (0.0236%). A1's fill rate would
    then be measured on orders never guaranteed to be maker fills --
    the exact number the fee-wall verdict depends on.

    Delta additionally rejects post_only unless the order is GTC
    (verified live on testnet 2026-10-03: "Post only flag is only
    available for gtc limit orders"), so the two must travel together.

    This asserts on the ACTUAL request body the transport received,
    not on the source text.
    """
    transport = FakeTransport()
    manager = armed_manager(tmp_path, monkeypatch, transport=transport)

    manager.place_limit_order(
        "BTCUSD", "BUY", 1, 84_000.0,
        entry=84_000.0, stop_loss=83_000.0, post_only=True,
    )

    posts = [c for c in transport.calls if c[0] == "POST"]
    assert posts, "no order was submitted"
    body = posts[0][2]
    assert body["post_only"] is True, (
        "post_only was dropped -- this rest is not maker-only"
    )
    assert body["time_in_force"] == "gtc", (
        "post_only without gtc is rejected by Delta"
    )
    assert body["order_type"] == "limit_order"


def test_reduce_only_and_iceberg_qty_reach_the_exchange(
    tmp_path, monkeypatch
):
    """The other two dropped flags must now be sent too."""
    transport = FakeTransport()
    manager = armed_manager(tmp_path, monkeypatch, transport=transport)

    manager.place_limit_order(
        "BTCUSD", "BUY", 1, 84_000.0,
        entry=84_000.0, stop_loss=83_000.0,
        reduce_only=True, iceberg_qty=1,
    )

    body = [c for c in transport.calls if c[0] == "POST"][0][2]
    assert body["reduce_only"] is True
    assert body["iceberg_qty"] == 1
    # A plain reduce-only order must NOT be marked post-only.
    assert "post_only" not in body
    assert "time_in_force" not in body


class _PositionTransport:
    """Answers the read close_position_market makes and records the POST
    body, so the side it CHOSE is assertable."""

    def __init__(self, position_row):
        self.position_row = position_row
        self.posts = []

    def get(self, path, params=None):
        if path == "/v2/positions":
            return {"success": True, "result": self.position_row}
        return {"success": True, "result": []}

    def post(self, path, body=None):
        self.posts.append(body or {})
        return {
            "success": True,
            "result": {"id": 1, "state": "closed",
                       "size": (body or {}).get("size")},
        }

    def _request(self, method, path, body=None):
        return self.post(path, body)


def test_close_sends_sell_for_a_long_reported_only_by_size(
    audit_dir, monkeypatch
):
    """`/v2/positions?product_id=...` answers a bare dict with size and
    entry_price and NO side. On 2026-10-16 that cost a whole flatten: the
    fills-based guess read /v2/fills?product_id=<id> and got the SAME ten
    rows back for ETHUSD, XRPUSD and PAXGUSD (same order ids, prices
    belonging to BTC/SOL/DOGE), so it sent BUY against three LONGS and
    the venue refused every close with no_position_for_reduce_only.
    Delta reports direction in the SIGN of size; this asserts the order
    that would actually reach the venue."""
    transport = _PositionTransport({"size": 1, "entry_price": "1.409"})
    manager = armed_manager(audit_dir, monkeypatch, transport=transport)

    manager.close_position_market("XRPUSD")

    assert transport.posts, "no order was sent"
    body = transport.posts[-1]
    assert body["side"] == "sell"
    assert body["size"] == 1
    assert body["reduce_only"] is True


def test_close_sends_buy_for_a_short_and_closes_the_whole_size(
    audit_dir, monkeypatch
):
    """The other sign, and the size: a short reported as -3 lots is closed
    by BUYING 3 -- not 1, and not with the sign in the payload."""
    transport = _PositionTransport({"size": -3, "entry_price": "2.0"})
    manager = armed_manager(audit_dir, monkeypatch, transport=transport)

    manager.close_position_market("XRPUSD")

    body = transport.posts[-1]
    assert body["side"] == "buy"
    assert body["size"] == 3
    assert body["reduce_only"] is True


def test_bracket_legs_are_tick_validated(audit_dir, monkeypatch):
    """2.1: a bracket leg that is not a multiple of the tick size is
    refused before the wire -- the same rule the entry already followed."""
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    with pytest.raises(ExecutionError, match="tick size"):
        manager.place_bracket_order(
            "BTCUSD", "BUY", 1, 76000.5, 77000.33, 75000.0,
            confirm_bracket=True,
        )
    assert transport.calls == []


def test_bracket_stop_above_entry_is_refused(audit_dir, monkeypatch):
    """2.1: a BUY whose stop rounds ABOVE the entry is an inverted bracket
    that would trigger immediately. Refused, not sent."""
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    with pytest.raises(ExecutionError, match="inverted"):
        manager.place_bracket_order(
            "BTCUSD", "BUY", 1, 76000.5, 77000.0, 76001.0,
            confirm_bracket=True,
        )
    assert transport.calls == []


def test_bracket_target_below_entry_is_refused(audit_dir, monkeypatch):
    """2.1: a BUY whose take-profit is at/below the entry is inverted."""
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    with pytest.raises(ExecutionError, match="inverted"):
        manager.place_bracket_order(
            "BTCUSD", "BUY", 1, 76000.5, 76000.0, 75000.0,
            confirm_bracket=True,
        )
    assert transport.calls == []


def test_bracket_sell_legs_inverted_is_refused(audit_dir, monkeypatch):
    """2.1: the mirror image. A SELL whose stop is below entry, or target
    above it, is inverted."""
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    # SELL stop below entry -> inverted
    with pytest.raises(ExecutionError, match="inverted"):
        manager.place_bracket_order(
            "BTCUSD", "SELL", 1, 76000.5, 75000.0, 75999.0,
            confirm_bracket=True,
        )
    assert transport.calls == []


def test_valid_bracket_still_passes_the_guard(audit_dir, monkeypatch):
    """2.1 control: a correctly-sided bracket (BUY: SL < entry < TP) is
    NOT refused by the new guard -- the guard only stops inverted legs."""
    transport = FakeTransport()
    manager = armed_manager(audit_dir, monkeypatch, transport)
    manager.place_bracket_order(
        "BTCUSD", "BUY", 1, 76000.5, 77000.0, 75000.0,
        confirm_bracket=True,
    )
    assert [c[1] for c in transport.calls] == ["/v2/orders", "/v2/orders"]
    assert transport.calls[0][2]["limit_price"] == "77000.0"
    assert transport.calls[1][2]["stop_price"] == "75000.0"
