"""The approved amount must be the ONLY balance the engine can size against.

It was applied at one call site (always_on_scanner) while
terminal_state_service called the SAME executor seam with the RAW
balance, so every GUI refresh bypassed the approval: the screen showed an
approved slice while sizing was computed against the whole account. The
rail now lives inside AnalysisService.analyze(), which is the method that
ticks the paper automation and the demo (real-order) service.

These tests pin three things a future refactor could break:

    - a live call is clipped to the approved slice,
    - a BACKTEST is never clipped (its balance is not the live account),
    - the rail is applied EXACTLY ONCE, so a fraction cannot compound
      (0.25 of 1.00 must be 0.25, never 0.0625).

The balance the engine actually saw is captured by wrapping
`decision.decide`, so the assertion is on what the pipeline really used
rather than on a re-derivation of it.
"""

import pytest

from app.services.active_wallet_service import active_wallet_service
from app.services.analysis_service import AnalysisService
from market_data.candle_service import CandleService


@pytest.fixture
def candles():
    loaded = CandleService().load(symbol="XRPUSD", resolution="1m")
    if not loaded:
        pytest.skip("no XRPUSD 1m candles in the archive")
    return loaded[-200:]


@pytest.fixture(autouse=True)
def no_execution(monkeypatch):
    """Analyze() IS the executor seam. Neutralise the executors so a test
    run can never write a paper position or a venue order."""
    from app.services import paper_trading_service as paper_module
    from app.services import demo_trading_service as demo_module

    monkeypatch.setattr(
        paper_module.paper_trading_service, "automation_tick", lambda d: None
    )
    monkeypatch.setattr(demo_module.demo_trading_service, "tick", lambda d: None)


def _capture_balance(service):
    """Wrap the decision engine so the balance it received is recorded."""
    seen = {}
    real = service.decision.decide

    def spy(*args, **kwargs):
        seen["balance"] = (
            args[2] if len(args) > 2 else kwargs.get("account_balance")
        )
        return real(*args, **kwargs)

    service.decision.decide = spy
    return seen


def test_analyze_clips_a_live_balance_to_the_approved_amount(
    monkeypatch, candles
):
    """An absolute approval is the ceiling on what the engine may size with."""
    monkeypatch.setattr(active_wallet_service, "_config", {"amount": 0.25})
    service = AnalysisService()
    seen = _capture_balance(service)

    service.analyze(
        candles, balance=1.0, symbol="XRPUSD", timeframe="1m",
        trade_mode="SCALP",
    )

    assert seen["balance"] == pytest.approx(0.25), (
        "the engine was handed a balance the operator did not approve"
    )


def test_an_approval_above_the_balance_is_capped_by_the_balance(
    monkeypatch, candles
):
    monkeypatch.setattr(active_wallet_service, "_config", {"amount": 99.0})
    service = AnalysisService()
    seen = _capture_balance(service)

    service.analyze(
        candles, balance=1.0, symbol="XRPUSD", timeframe="1m",
        trade_mode="SCALP",
    )

    assert seen["balance"] == pytest.approx(1.0)


def test_a_backtest_balance_is_never_clipped(monkeypatch, candles):
    """A backtest's $1 is not the live account. Clipping it would make every
    historical result depend on the operator's live approval."""
    monkeypatch.setattr(active_wallet_service, "_config", {"amount": 0.05})
    service = AnalysisService()
    seen = _capture_balance(service)

    service.analyze(
        candles, balance=1.0, symbol="XRPUSD", timeframe="1m",
        trade_mode="SCALP", backtest=True,
    )

    assert seen["balance"] == pytest.approx(1.0), (
        "a backtest was clipped by the live approval"
    )


def test_the_rail_is_applied_exactly_once_for_a_fraction(monkeypatch, candles):
    """Single application is load-bearing: effective_balance is NOT
    idempotent for a fraction, so a second pass would turn 0.25 of 1.00
    into 0.0625 and quietly quarter the operator's risk."""
    monkeypatch.setattr(active_wallet_service, "_config", {"fraction": 0.25})
    service = AnalysisService()
    seen = _capture_balance(service)

    service.analyze(
        candles, balance=1.0, symbol="XRPUSD", timeframe="1m",
        trade_mode="SCALP",
    )

    assert seen["balance"] == pytest.approx(0.25), (
        "the rail was applied more than once (a fraction compounds)"
    )


def test_no_balance_means_nothing_to_clip(monkeypatch, candles):
    """Panel callers pass no balance; the rail must not invent one."""
    monkeypatch.setattr(active_wallet_service, "_config", {"amount": 0.25})
    service = AnalysisService()
    seen = _capture_balance(service)

    service.analyze(candles, symbol="XRPUSD", timeframe="1m")

    assert seen["balance"] is None
