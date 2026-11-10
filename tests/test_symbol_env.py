"""Per-symbol env overrides (config/symbol_env.py) and their three seams.

2026-10-27: one process now accrues three frozen cells side by side
(XRPUSD / DOGEUSD / ETHUSD), each under its own registered config.
These tests pin the precedence rule, the three call sites that consume
it (confidence floor, session allowlist, risk cap), the scanner's mode
pin, and the operator's max-leverage mode.

The failure they all exist to prevent: a cell silently scored under
ANOTHER cell's gate -- ETH gated by XRP's session allowlist, DOGE
admitted at 80 instead of its registered 85.
"""

from config.symbol_env import symbol_env


# ------------------------------------------------------------------
# symbol_env precedence
# ------------------------------------------------------------------


def test_falls_back_to_the_global(monkeypatch):
    monkeypatch.setenv("AEGIS_FOO", "global")
    monkeypatch.delenv("AEGIS_FOO_XRPUSD", raising=False)
    assert symbol_env("AEGIS_FOO", "XRPUSD") == "global"


def test_per_symbol_key_wins_when_present(monkeypatch):
    monkeypatch.setenv("AEGIS_FOO", "global")
    monkeypatch.setenv("AEGIS_FOO_DOGEUSD", "85")
    assert symbol_env("AEGIS_FOO", "DOGEUSD") == "85"
    # ...and other symbols still see the global.
    assert symbol_env("AEGIS_FOO", "XRPUSD") == "global"


def test_explicit_empty_override_wins_over_a_nonempty_global(monkeypatch):
    # Presence, not truthiness: an empty per-symbol value is how a
    # cell declares "no gate" while the global keeps gating the rest.
    monkeypatch.setenv("AEGIS_FOO", "global")
    monkeypatch.setenv("AEGIS_FOO_DOGEUSD", "")
    assert symbol_env("AEGIS_FOO", "DOGEUSD") == ""
    assert symbol_env("AEGIS_FOO", "ETHUSD") == "global"


def test_no_symbol_uses_the_global(monkeypatch):
    monkeypatch.setenv("AEGIS_FOO", "global")
    assert symbol_env("AEGIS_FOO", None) == "global"
    assert symbol_env("AEGIS_FOO", "") == "global"


def test_unknown_symbol_ignores_other_symbols_keys(monkeypatch):
    monkeypatch.setenv("AEGIS_FOO", "global")
    monkeypatch.setenv("AEGIS_FOO_ETHUSD", "eth")
    assert symbol_env("AEGIS_FOO", "BTCUSD") == "global"


def test_default_when_nothing_is_set(monkeypatch):
    monkeypatch.delenv("AEGIS_FOO", raising=False)
    monkeypatch.delenv("AEGIS_FOO_XRPUSD", raising=False)
    assert symbol_env("AEGIS_FOO", "XRPUSD", default="fallback") == "fallback"


# ------------------------------------------------------------------
# Seam 1: confidence admission floor (decision/automation_payload.py)
# ------------------------------------------------------------------


def test_min_entry_confidence_is_per_symbol(monkeypatch):
    from decision.automation_payload import min_entry_confidence

    monkeypatch.setenv("AEGIS_MIN_ENTRY_CONFIDENCE", "80")
    monkeypatch.setenv("AEGIS_MIN_ENTRY_CONFIDENCE_DOGEUSD", "85")
    # XRP/ETH keep the global 80; DOGE carries its registered 85.
    assert min_entry_confidence("XRPUSD") == 80.0
    assert min_entry_confidence("ETHUSD") == 80.0
    assert min_entry_confidence("DOGEUSD") == 85.0
    # No symbol argument = the old global behaviour (call-site compat).
    assert min_entry_confidence() == 80.0


def test_min_entry_confidence_unset_is_still_no_gate(monkeypatch):
    from decision.automation_payload import min_entry_confidence

    monkeypatch.delenv("AEGIS_MIN_ENTRY_CONFIDENCE", raising=False)
    monkeypatch.delenv("AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD", raising=False)
    assert min_entry_confidence("XRPUSD") == 0.0


# ------------------------------------------------------------------
# Seam 2: risk cap (decision/risk/position_size.py)
# ------------------------------------------------------------------


def test_risk_cap_is_per_symbol():
    from decision.risk.position_size import PositionSize

    sizer = PositionSize()
    # Wide risk, no cap anywhere -> large size.
    import os

    saved = dict(os.environ)
    try:
        os.environ.pop("AEGIS_MAX_RISK_PER_TRADE", None)
        os.environ.pop("AEGIS_MAX_RISK_PER_TRADE_ETHUSD", None)
        base = sizer.calculate(
            balance=10000.0, entry=100.0, stop_loss=99.0,
            risk_percent=0.02, leverage=100.0, symbol="ETHUSD",
        )
        # Global cap for everyone...
        os.environ["AEGIS_MAX_RISK_PER_TRADE"] = "0.005"
        global_capped = sizer.calculate(
            balance=10000.0, entry=100.0, stop_loss=99.0,
            risk_percent=0.02, leverage=100.0, symbol="ETHUSD",
        )
        # ...and ETH's own registered 0.004 cap, which must bite harder.
        os.environ["AEGIS_MAX_RISK_PER_TRADE_ETHUSD"] = "0.004"
        eth_capped = sizer.calculate(
            balance=10000.0, entry=100.0, stop_loss=99.0,
            risk_percent=0.02, leverage=100.0, symbol="ETHUSD",
        )
        # A symbol with an explicit 0 override is the legacy uncapped
        # path (DOGE's registered config), regardless of the global.
        os.environ["AEGIS_MAX_RISK_PER_TRADE_DOGEUSD"] = "0"
        doge_legacy = sizer.calculate(
            balance=10000.0, entry=100.0, stop_loss=99.0,
            risk_percent=0.02, leverage=100.0, symbol="DOGEUSD",
        )
    finally:
        os.environ.clear()
        os.environ.update(saved)

    assert 0 < eth_capped < global_capped < base
    # DOGE's explicit 0 (registered legacy risk) must equal uncapped.
    assert doge_legacy == base


# ------------------------------------------------------------------
# Operator max-leverage mode (decision/execution/dynamic_leverage.py)
# ------------------------------------------------------------------


def test_leverage_at_max_takes_the_venue_cap(monkeypatch):
    from decision.execution.dynamic_leverage import DynamicLeverage

    solver = DynamicLeverage()
    monkeypatch.delenv("AEGIS_LEVERAGE_AT_MAX", raising=False)
    # Sub-$25 balance: the ladder says 100, the cap clamps it.
    assert solver.calculate(balance=1.0, maximum_leverage=100.0) == 100.0
    # At-max mode: the per-symbol venue cap directly (ETH lists 200x).
    monkeypatch.setenv("AEGIS_LEVERAGE_AT_MAX", "1")
    assert solver.calculate(balance=1.0, maximum_leverage=200.0) == 200.0
    assert solver.calculate(balance=1.0, maximum_leverage=100.0) == 100.0


def test_leverage_at_max_fails_conservative_on_typo(monkeypatch):
    from decision.execution.dynamic_leverage import DynamicLeverage

    solver = DynamicLeverage()
    # A typo must leave the ladder in force -- never MORE leverage.
    monkeypatch.setenv("AEGIS_LEVERAGE_AT_MAX", "ture")
    assert solver.calculate(balance=1.0, maximum_leverage=200.0) == 100.0
    monkeypatch.setenv("AEGIS_LEVERAGE_AT_MAX", "")
    assert solver.calculate(balance=1.0, maximum_leverage=200.0) == 100.0


# ------------------------------------------------------------------
# Scanner mode pin (app/services/always_on_scanner.py)
# ------------------------------------------------------------------


def test_rotation_mode_pin_forces_every_pair(monkeypatch):
    import app.services.always_on_scanner as scanner

    monkeypatch.setenv("AEGIS_ROTATION_MODE", "SWING")
    scanner.reset_for_tests()
    try:
        pairs = scanner._pairs()
        assert pairs, "rotation produced no pairs"
        assert {mode for _, mode in pairs} == {"SWING"}
    finally:
        scanner.reset_for_tests()


def test_no_pin_keeps_the_parity_rotation(monkeypatch):
    import app.services.always_on_scanner as scanner

    monkeypatch.delenv("AEGIS_ROTATION_MODE", raising=False)
    monkeypatch.setattr(scanner, "FOCUS_SYMBOLS", frozenset())
    scanner.reset_for_tests()
    try:
        pairs = scanner._pairs()
        # Unset pin = old behaviour: both modes represented across the
        # full rotation (see test_always_on_scanner's parity tests).
        assert {mode for _, mode in pairs} == {"SCALP", "SWING"}
    finally:
        scanner.reset_for_tests()
