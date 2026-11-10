"""B4: the abstention gate, and the refusal it has to count.

Pinned here are the roadmap's own claims (§3.3, B4):

  * a cell whose condition is UNTESTED produces NO entry in that
    condition;
  * the refusal is counted in the funnel, so it is visible rather than
    a silent absence of trades;
  * a missing policy refuses — the gate must not pass simply because
    nobody wrote the file;
  * backtests and collection mode stand it down, because they are how a
    condition BECOMES tested.

The measured starting point, from
docs/CONDITION_COVERAGE_2026_10_19.md: VOLATILE has zero bars and
TRANSITION has zero bars on the entire live roster. Those two refusals
are the whole point of the module.
"""

from __future__ import annotations

import json

import pytest

from decision import condition_abstention as abstention
from decision.condition_abstention import (
    CONDITIONS,
    condition_for,
    evaluate,
    is_untested,
)


@pytest.fixture(autouse=True)
def _reset_policy_cache():
    abstention._reset_cache()
    yield
    abstention._reset_cache()


@pytest.fixture
def policy_file(tmp_path, monkeypatch):
    """Write a policy where the gate looks for one, and reload it."""
    path = tmp_path / "condition_abstention_policy.json"
    monkeypatch.setattr(abstention, "ABSTENTION_POLICY_PATH", path)
    abstention._reset_cache()

    def write(cells):
        path.write_text(
            json.dumps({"min_bars_per_condition": 500, "cells": cells}),
            encoding="utf-8",
        )
        abstention._reset_cache()

    return write


def _cell(**overrides):
    base = {name: {"bars": 5000, "tested": True, "share": 20.0}
            for name in CONDITIONS}
    base.update(overrides)
    return base


BULL = {"regime": "TRENDING_BULL", "strength": "STRONG", "volatility": "LOW"}
VOLATILE = {"regime": "VOLATILE", "strength": "WEAK", "volatility": "HIGH"}
RANGING_HIGH = {"regime": "RANGING", "strength": "WEAK", "volatility": "HIGH"}
UNKNOWN = {"regime": "UNKNOWN", "strength": "WEAK", "volatility": "LOW"}


def test_the_condition_names_match_the_coverage_labeller():
    from tools.condition_coverage import CONDITIONS as LABELLER

    assert tuple(CONDITIONS) == tuple(LABELLER)


# ---------------------------------------------------------- labelling


def test_regime_maps_to_the_roadmaps_conditions():
    assert condition_for(BULL) == "TRENDING_BULL"
    assert condition_for(
        {"regime": "TRENDING_BEAR", "strength": "STRONG"}
    ) == "TRENDING_BEAR"
    assert condition_for(VOLATILE) == "VOLATILE"
    assert condition_for(RANGING_HIGH) == "RANGING_HIGH_VOL"
    assert condition_for(
        {"regime": "RANGING", "volatility": "LOW"}
    ) == "RANGING_LOW_VOL"
    assert condition_for(UNKNOWN) == "TRANSITION"


def test_an_unrecognised_regime_is_transition_not_a_free_pass():
    """Unknown must never fall through to 'allowed'."""
    assert condition_for({"regime": "SOMETHING_NEW"}) == "TRANSITION"
    assert condition_for(None) == "TRANSITION"


# ------------------------------------------------------------ the gate


def test_a_tested_condition_is_allowed(policy_file):
    policy_file({"XRPUSD": _cell()})
    ok, why = evaluate("XRPUSD", BULL)
    assert ok, why


def test_a5_untested_produces_no_entry(policy_file):
    """The B4 acceptance test, stated verbatim: a cell with A5 UNTESTED
    produces no entry in A5."""
    policy_file({"XRPUSD": _cell(VOLATILE={"bars": 0, "tested": False})})

    ok, why = evaluate("XRPUSD", VOLATILE)

    assert ok is False
    assert "VOLATILE" in why
    assert "never measured" in why


def test_the_real_measured_roster_abstains_in_volatile_and_transition(
    policy_file,
):
    """The live starting point: both conditions have zero bars."""
    policy_file({
        sym: _cell(
            VOLATILE={"bars": 0, "tested": False},
            TRANSITION={"bars": 0, "tested": False},
        )
        for sym in ("XRPUSD", "DOGEUSD", "ETHUSD")
    })

    for symbol in ("XRPUSD", "DOGEUSD", "ETHUSD"):
        assert evaluate(symbol, VOLATILE)[0] is False
        assert evaluate(symbol, UNKNOWN)[0] is False
        # ...while the measured conditions still trade.
        assert evaluate(symbol, BULL)[0] is True


def test_a_missing_policy_refuses_everything(policy_file):
    """Fail-closed: no file is 'never measured', not 'measured fine'."""
    ok, why = evaluate("XRPUSD", BULL)
    assert ok is False
    assert "never been measured" in why or "no abstention policy" in why


def test_a_symbol_absent_from_the_policy_refuses(policy_file):
    policy_file({"XRPUSD": _cell()})
    ok, why = evaluate("DOGEUSD", BULL)
    assert ok is False
    assert "no measured coverage" in why


def test_a_condition_absent_from_a_cell_refuses(policy_file):
    cell = _cell()
    del cell["VOLATILE"]
    policy_file({"XRPUSD": cell})
    ok, why = evaluate("XRPUSD", VOLATILE)
    assert ok is False
    assert "unknown, not tested" in why


def test_an_empty_symbol_refuses(policy_file):
    policy_file({"XRPUSD": _cell()})
    assert evaluate("", BULL)[0] is False
    assert evaluate(None, BULL)[0] is False


# -------------------------------------------------------- stand-downs


def test_a_backtest_is_exempt(policy_file):
    """A backtest is how a condition becomes tested; gating it would
    make the condition untestable forever."""
    policy_file({"XRPUSD": _cell(VOLATILE={"bars": 0, "tested": False})})
    ok, why = evaluate("XRPUSD", VOLATILE, backtest=True)
    assert ok is True
    assert "measurement mode" in why


def test_collection_mode_is_exempt(policy_file):
    """Collection accrues labelled rows in the markets gates refuse."""
    policy_file({"XRPUSD": _cell(VOLATILE={"bars": 0, "tested": False})})
    ok, why = evaluate("XRPUSD", VOLATILE, collecting=True)
    assert ok is True


def test_live_and_demo_are_not_exempt(policy_file):
    policy_file({"XRPUSD": _cell(VOLATILE={"bars": 0, "tested": False})})
    assert evaluate("XRPUSD", VOLATILE, backtest=False,
                    collecting=False)[0] is False


# ------------------------------------------------------------- helpers


def test_is_untested_reads_the_policy(policy_file):
    policy_file({"XRPUSD": _cell(VOLATILE={"bars": 0, "tested": False})})
    assert is_untested("XRPUSD", "VOLATILE") is True
    assert is_untested("XRPUSD", "TRENDING_BULL") is False
    assert is_untested("NOPE", "TRENDING_BULL") is True


def test_is_untested_is_true_without_a_policy(policy_file):
    assert is_untested("XRPUSD", "TRENDING_BULL") is True


# --------------------------------------------------- the funnel count


class _ForcedStrategy:
    """Deterministic strategy layer: always a valid BUY candidate."""

    def evaluate(self, analysis, symbol=None):
        return {
            "strategy": "XRP Momentum",
            "valid": True,
            "side": "BUY",
            "confidence": 90,
            "reason": "test fixture",
        }


def _force_confidence(engine, score=90):
    """Pin the confidence components, never the decision chain.

    The blend derives from market data this fixture does not carry, so
    un-forced it computes ~17 and the candidate dies at the confidence
    floor long before the gate under test. Forcing the SCORING inputs
    keeps decide() -> strategy -> gates intact.

    Copied from tests/test_leverage_ceiling_clamp.py, which drives the
    same real chain.
    """
    engine.dynamic_confidence.calculate = lambda analysis, strategy: score
    engine.confluence.calculate = lambda *a, **k: {
        "bias": "BUY",
        "score": score,
        "bull_score": score,
        "bear_score": 10,
        "approved": True,
        "reasons": ["BOS confirmed", "Bullish order block demand"],
    }
    engine.ai_score.calculate = lambda *a, **k: {"score": score,
                                                 "breakdown": {}}
    engine.trend_strength.calculate = lambda *a, **k: {"score": score}
    engine.volatility.calculate = lambda *a, **k: {"score": score}
    confirmed = {
        "confirmed": True,
        "score": score,
        "reasons": ["forced test confirmation"],
    }
    engine.entry_trigger.confirm = lambda *a, **k: dict(confirmed)
    engine.volume.confirm = lambda *a, **k: dict(confirmed)
    engine.multi_timeframe.analyze = lambda *a, **k: dict(confirmed)
    engine.probability.calculate = lambda *a, **k: {
        "bull": score,
        "bear": 100 - score,
    }
    engine.trade_quality.calculate = lambda *a, **k: "A"
    engine.final_risk.calculate = lambda *a, **k: {
        "score": 20,
        "level": "LOW",
        "reasons": [],
    }
    # Bypass the TRANSITION ban specifically, so the abstention gate is
    # the thing under test rather than a second ban that fires first.
    engine.market_state.calculate = lambda *a, **k: "TRENDING"


def _analysis(symbol="XRPUSD", price=1.49, regime="VOLATILE"):
    return {
        "symbol": symbol,
        "regime": regime,
        "trend": "SIDEWAYS",
        "momentum": "NEUTRAL",
        "strength": "WEAK",
        "volatility": "HIGH",
        "price": price,
        "close": price,
        "recommendation": "HOLD",
        "indicators": {
            "vwap": price,
            "atr14": 0.005,
            "rsi14": 55.0,
            "adx14": 20.0,
            "close": price,
        },
        "candles": [
            {"open": price, "high": price * 1.003,
             "low": price * 0.997, "close": price}
        ] * 45,
        "higher_timeframes": {
            "5m": {"trend": "BULLISH", "strength": "STRONG"},
            "15m": {"trend": "BULLISH", "strength": "MODERATE"},
        },
    }


def _force_geometry(monkeypatch):
    """Give the fixture a computable stop, so `side` is never WAIT.

    `swing_levels` needs real 15m structure this fixture does not carry,
    so on the live path (backtest=False) it returns None and line 822 of
    decision_engine sets side=WAIT *before* the abstention gate — no
    counter, no abstention, a silent pass that would look like the gate
    working. Forcing the GEOMETRY (not the gates) is the same discipline
    _force_confidence applies to the scoring inputs.
    """
    from decision.decision_engine import swing_levels

    def _levels(side, price, candles, **_kwargs):
        buying = str(side).upper() == "BUY"
        return (
            price * (0.985 if buying else 1.015),
            price * (1.045 if buying else 0.955),
            0.005,
        )

    monkeypatch.setattr("decision.decision_engine.swing_levels", _levels)
    monkeypatch.setattr("decision.decision_engine.scalp_levels", _levels)
    return swing_levels


def _decide(policy_file, symbol, regime, backtest=False, monkeypatch=None):
    """Drive the REAL decide() with the abstention policy fixed."""
    from decision.decision_engine import DecisionEngine

    policy_file({
        symbol: _cell(
            VOLATILE={"bars": 0, "tested": False},
            TRANSITION={"bars": 0, "tested": False},
        )
    })

    engine = DecisionEngine()
    engine.strategy = _ForcedStrategy()
    _force_confidence(engine)
    if monkeypatch is not None:
        _force_geometry(monkeypatch)
    analysis = _analysis(symbol=symbol, regime=regime)
    structure = {"bos": {}, "choch": {}, "liquidity": {}}
    return engine.decide(
        analysis,
        1.49,
        100.0,
        analysis["candles"],
        structure,
        {"valid": False},
        {"valid": False},
        {"valid": False},
        {"valid": False, "quality": "LOW"},
        {"valid": False, "filled": False},
        {"valid": True, "direction": "BUY", "score": 10,
         "quality": "HIGH", "buy_side": False, "sell_side": False},
        {"zone": "DISCOUNT"},
        {"valid": False},
        {"valid": False},
        trade_mode="SWING",
        backtest=backtest,
    )


def test_the_decision_engine_counts_the_refusal(policy_file, monkeypatch):
    """The refusal has to be counted, or it reads as 'no trades today'.

    Roadmap B4's acceptance test, verbatim: "the refusal is counted in
    the funnel".
    """
    from decision.decision_engine import funnel_report

    funnel_report()  # reset the process-wide counter
    decision = _decide(policy_file, "XRPUSD", "VOLATILE",
                       monkeypatch=monkeypatch)
    snapshot = funnel_report()

    assert snapshot.get("gate_condition_abstention", 0) == 1
    assert decision.get("side") in (None, "WAIT"), decision.get("side")


def test_a_tested_condition_is_not_counted(policy_file, monkeypatch):
    """The counter must fire for the abstention, not for every trade.

    Same fixture, RANGING (tested on XRPUSD): zero abstentions.
    """
    from decision.decision_engine import funnel_report

    funnel_report()
    _decide(policy_file, "XRPUSD", "RANGING", monkeypatch=monkeypatch)
    snapshot = funnel_report()

    assert snapshot.get("gate_condition_abstention", 0) == 0


def test_a_backtest_is_not_abstained_by_the_engine(policy_file,
                                                   monkeypatch):
    """The stand-down reaches the decision path, not just the module."""
    from decision.decision_engine import funnel_report

    funnel_report()
    _decide(policy_file, "XRPUSD", "VOLATILE", backtest=True,
            monkeypatch=monkeypatch)
    snapshot = funnel_report()

    assert snapshot.get("gate_condition_abstention", 0) == 0
