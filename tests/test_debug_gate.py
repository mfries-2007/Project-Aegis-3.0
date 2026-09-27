"""Debug-print gate: live silence, backtest verbosity, env overrides.

2026-09-27: the decision/strategy engines printed full analysis blocks
per tick — 26 MB of stdout by 13:00 in the always-on scanner. The gate
flips on call context (backtest keeps the evidence trail) with env
overrides for both directions.
"""
import importlib
import io
import contextlib

from decision import debug_gate


def _set_env(monkeypatch, debug=None, quiet=None):
    if debug is None:
        monkeypatch.delenv("AEGIS_DEBUG", raising=False)
    else:
        monkeypatch.setenv("AEGIS_DEBUG", debug)
    if quiet is None:
        monkeypatch.delenv("AEGIS_QUIET", raising=False)
    else:
        monkeypatch.setenv("AEGIS_QUIET", quiet)


def test_live_default_is_silent(monkeypatch):
    _set_env(monkeypatch)
    assert debug_gate.debug_enabled(backtest=False) is False


def test_backtest_default_is_verbose(monkeypatch):
    _set_env(monkeypatch)
    assert debug_gate.debug_enabled(backtest=True) is True


def test_aegis_debug_forces_verbose_everywhere(monkeypatch):
    _set_env(monkeypatch, debug="1")
    assert debug_gate.debug_enabled(backtest=False) is True


def test_aegis_quiet_forces_silent_even_in_backtest(monkeypatch):
    _set_env(monkeypatch, quiet="1")
    assert debug_gate.debug_enabled(backtest=True) is False


def test_maybe_print_noop_when_disabled(monkeypatch):
    _set_env(monkeypatch)
    p = debug_gate.maybe_print(debug_gate.debug_enabled(False))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        p("should not appear", 42)
    assert buf.getvalue() == ""


def test_maybe_print_emits_when_enabled(monkeypatch):
    _set_env(monkeypatch)
    p = debug_gate.maybe_print(debug_gate.debug_enabled(True))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        p("evidence", 42)
    assert "evidence" in buf.getvalue()
    assert "42" in buf.getvalue()


def test_decision_engine_live_tick_prints_nothing(monkeypatch):
    # The full decide() path with a forced candidate: live context must
    # emit ZERO stdout (the 26 MB/day regression), backtest keeps blocks.
    _set_env(monkeypatch)
    from decision import decision_engine as de
    from tests.test_correlation_tax import (
        _ForcedStrategy,
        _analysis,
    )

    engine = de.DecisionEngine()
    engine.strategy = _ForcedStrategy()
    analysis = _analysis()
    analysis["symbol"] = "BTCUSD"
    structure = {"bos": {}, "choch": {}, "liquidity": {}}
    def run(backtest):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            engine.decide(
                analysis,
                100.0,
                500.0,
                analysis["candles"],
                structure,
                {"valid": False},           # setup
                {"valid": False},           # pullback
                {"valid": False},           # trigger
                {"valid": False, "quality": "LOW"},   # order_block
                {"valid": False, "filled": False},    # fvg
                {                           # liquidity (weak bearish)
                    "valid": True, "direction": "SELL", "score": 10,
                    "quality": "HIGH", "buy_side": False,
                    "sell_side": False,
                },
                {"zone": "PREMIUM"},        # premium_discount
                {"valid": False},           # supply_demand
                backtest=backtest,
            )
        return len(buf.getvalue())

    live_chars = run(False)
    backtest_chars = run(True)

    assert live_chars == 0
    assert backtest_chars > 1000  # the evidence trail is intact
