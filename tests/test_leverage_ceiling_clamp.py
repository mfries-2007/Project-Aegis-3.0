"""The leverage-ceiling clamp: the gate that was starving XRP entries.

THE STARVATION THIS PINS
------------------------
On a sub-$5 balance DynamicLeverage resolves 100x (the venue ceiling).
At 100x the liquidation price sits ~0.25% from entry (1/100 - MMR),
while the fee wall forces a stop no tighter than 0.472% of price — so
the entry-side liquidation veto (decision/risk/liquidation.check_entry,
a HARD veto on execution_ready) refused EVERY XRP candidate. The
signals cleared their confidence floor and then died at execution_ready
forever: the funnel starved at the last gate, which is exactly the
2026-10-10 operator report ("XRP signals clear their confidence floor
but never become execution_ready").

The guard vetoes the LEVERAGE, not the trade (its own suite pins that:
tests/test_entry_liquidation_guard.py — the same geometry passes below
the ~68x ceiling). So the engine must clamp the leverage it resolves
instead of handing the candidate layer a number that is already known
to be untradeable. These tests drive the REAL DecisionEngine.decide()
and pin:
  1. the clamp fires and is counted in the funnel,
  2. the clamped candidate is execution_ready (the starvation is gone),
  3. the clamped leverage equals the module's own ceiling (no second,
     hand-tuned threshold that could drift away from it),
  4. unleveraged / no-stop paths never see the clamp.
"""

from __future__ import annotations

import pytest

from decision.decision_engine import FUNNEL, DecisionEngine
from decision.risk.liquidation import (
    check_entry,
    safe_leverage_for_stop,
)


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


def _analysis(symbol="XRPUSD", price=1.49):
    return {
        "symbol": symbol,
        "regime": "RANGING",
        "trend": "SIDEWAYS",
        "momentum": "NEUTRAL",
        "strength": "WEAK",
        "volatility": "LOW",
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
            {
                "open": price,
                "high": price * 1.003,
                "low": price * 0.997,
                "close": price,
            }
        ]
        * 45,
        # Present so the mtf confirmer's branch is exercised (the
        # confirmer itself is forced in _force_confidence).
        "higher_timeframes": {
            "5m": {"trend": "BULLISH", "strength": "STRONG"},
            "15m": {"trend": "BULLISH", "strength": "MODERATE"},
        },
    }


def _force_confidence(engine, score=90):
    """Pin the confidence blend above the XRP floor (75).

    The blend is 30% dynamic + 30% confluence + 20% AI + 10% trend +
    5% regime + 5% volatility, and every component derives from market
    data this fixture does not have — the un-forced blend computes 17
    and the candidate dies at the confidence floor before ever
    reaching the clamp under test. Forcing the SCORING components (not
    the decision path) keeps the real decide() -> candidate ->
    liquidation-guard chain intact.
    """
    engine.dynamic_confidence.calculate = lambda analysis, strategy: score
    engine.confluence.calculate = lambda *a, **k: {
        "bias": "BUY",
        "score": score,
        "bull_score": score,
        "bear_score": 10,
        "approved": True,
        # The confluence-count gate needs >= 2 directional reasons
        # (single-indicator triggers caused the 12-22% WR baseline).
        "reasons": ["BOS confirmed", "Bullish order block demand"],
    }
    engine.ai_score.calculate = lambda *a, **k: {
        "score": score,
        "breakdown": {},
    }
    engine.trend_strength.calculate = lambda *a, **k: {"score": score}
    engine.volatility.calculate = lambda *a, **k: {"score": score}
    # EXECUTE-grade verdicts additionally require all three execution
    # confirmations (trigger/volume/mtf), which derive from candle and
    # higher-timeframe data this fixture does not carry. The verdict
    # BAND is not what these tests pin — the leverage clamp is — so
    # the three confirmers are forced confirmed.
    confirmed = {
        "confirmed": True,
        "score": score,
        "reasons": ["forced test confirmation"],
    }
    engine.entry_trigger.confirm = lambda *a, **k: dict(confirmed)
    engine.volume.confirm = lambda *a, **k: dict(confirmed)
    engine.multi_timeframe.analyze = lambda *a, **k: dict(confirmed)
    # Verdict bands additionally read the probability edge, the trade
    # quality grade, the final risk score and the market state (a
    # TRANSITION state bans even a confirmed side). Same rationale:
    # pin the scoring inputs, never the decision chain under test.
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
    engine.market_state.calculate = lambda *a, **k: "TRENDING"


def _decide(balance=1.0, price=1.49, symbol="XRPUSD", trade_mode="SCALP"):
    engine = DecisionEngine()
    engine.strategy = _ForcedStrategy()
    _force_confidence(engine)
    analysis = _analysis(symbol=symbol, price=price)
    structure = {"bos": {}, "choch": {}, "liquidity": {}}
    return engine.decide(
        analysis,
        price,
        balance,
        analysis["candles"],
        structure,
        {"valid": False},
        {"valid": False},
        {"valid": False},
        {"valid": False, "quality": "LOW"},
        {"valid": False, "filled": False},
        {
            "valid": True,
            "direction": "BUY",
            "score": 10,
            "quality": "HIGH",
            "buy_side": False,
            "sell_side": False,
        },
        {"zone": "DISCOUNT"},
        {"valid": False},
        {"valid": False},
        trade_mode=trade_mode,
        backtest=True,
    )


@pytest.fixture(autouse=True)
def _unverified_default_mmr(monkeypatch):
    monkeypatch.delenv("AEGIS_MAINTENANCE_MARGIN", raising=False)


def test_the_sub_five_dollar_balance_no_longer_vetoes_every_xrp_entry():
    """The starvation itself: a $1 balance resolved 100x, and the
    entry veto refused it on every tick. The clamp trades the same
    signal at the ceiling instead of refusing it."""
    decision = _decide(balance=1.0)
    candidate = decision["trade_candidate"]

    assert candidate["candidate_valid"] is True, "the signal is fine"
    assert candidate["liquidation_veto"] is False, (
        "the entry guard still vetoes: the clamp is not applied"
    )
    assert candidate["execution_ready"] is True


def test_the_clamped_leverage_equals_the_modules_own_ceiling():
    """No second threshold: the leverage the ENGINE hands to the
    candidate layer must be the ceiling safe_leverage_for_stop()
    computes for THIS stop — a hand-tuned copy would drift away from
    the guard it must agree with (the same failure mode the
    duplicated 1.5 buffer caused).

    The assertion is on the ENGINE's output (spied at the candidate
    call), not on the candidate's final liquidation_leverage: on the
    sandbox path the candidate layer applies its own documented
    policy cap (decision/execution/sandbox_leverage.py, 25x) on top,
    which only ever lowers further.
    """
    engine = DecisionEngine()
    engine.strategy = _ForcedStrategy()
    _force_confidence(engine)

    seen = {}
    original = engine.trade_candidate.evaluate

    def spy(**kwargs):
        seen["leverage"] = kwargs.get("leverage")
        seen["stop_loss"] = kwargs.get("stop_loss")
        seen["entry"] = kwargs.get("entry")
        return original(**kwargs)

    engine.trade_candidate.evaluate = spy

    analysis = _analysis()
    structure = {"bos": {}, "choch": {}, "liquidity": {}}
    engine.decide(
        analysis,
        1.49,
        1.0,
        analysis["candles"],
        structure,
        {"valid": False},
        {"valid": False},
        {"valid": False},
        {"valid": False, "quality": "LOW"},
        {"valid": False, "filled": False},
        {
            "valid": True,
            "direction": "BUY",
            "score": 10,
            "quality": "HIGH",
            "buy_side": False,
            "sell_side": False,
        },
        {"zone": "DISCOUNT"},
        {"valid": False},
        {"valid": False},
        trade_mode="SCALP",
        backtest=True,
    )

    stop_fraction = (
        abs(seen["entry"] - seen["stop_loss"]) / seen["entry"]
    )
    ceiling = safe_leverage_for_stop(stop_fraction)

    assert ceiling is not None
    assert seen["leverage"] == pytest.approx(ceiling), (
        "engine leverage is not the guard's ceiling"
    )


def test_the_clamped_candidate_actually_passes_the_guard_it_was_clamped_for():
    """End-to-end agreement: check_entry() on the candidate's own
    geometry and clamped leverage passes — the clamp and the veto can
    never disagree, because they share one ceiling function."""
    decision = _decide(balance=1.0)
    candidate = decision["trade_candidate"]

    verdict = check_entry(
        candidate["side"],
        candidate["entry"],
        candidate["stop_loss"],
        candidate["liquidation_leverage"],
    )
    assert verdict["passed"] is True
    assert candidate["liquidation_check"]["passed"] is True


def test_the_clamp_is_counted_in_the_funnel():
    """The funnel is how entry starvation is diagnosed: a clamp that
    fires invisibly is indistinguishable from one that never fires."""
    before = FUNNEL.get("leverage_clamped_to_ceiling", 0)
    _decide(balance=1.0)
    after = FUNNEL.get("leverage_clamped_to_ceiling", 0)

    assert after > before, "the clamp fired but nothing recorded it"


def test_the_unclamped_balance_is_untouched():
    """A balance whose leverage is already below the ceiling behaves
    exactly as before — the clamp must not be a new source of
    leverage changes for safe geometry."""
    decision = _decide(balance=10_000.0)  # resolves ~15x
    candidate = decision["trade_candidate"]

    stop_fraction = (
        abs(candidate["entry"] - candidate["stop_loss"])
        / candidate["entry"]
    )
    ceiling = safe_leverage_for_stop(stop_fraction)
    assert ceiling is not None and candidate["liquidation_leverage"] < ceiling


def test_a_wait_decision_never_touches_the_clamp():
    """No side, no stop: the clamp must not raise or count."""
    from tests.test_correlation_tax import _analysis

    engine = DecisionEngine()
    engine.strategy = type(
        "W",
        (),
        {
            "evaluate": staticmethod(
                lambda analysis, symbol=None: {
                    "strategy": "WaitOnly",
                    "valid": False,
                    "side": None,
                    "confidence": 0,
                }
            )
        },
    )()
    _force_confidence(engine)
    before = FUNNEL.get("leverage_clamped_to_ceiling", 0)
    analysis = _analysis()
    analysis["symbol"] = "XRPUSD"
    structure = {"bos": {}, "choch": {}, "liquidity": {}}
    decision = engine.decide(
        analysis,
        analysis["price"],
        1.0,
        analysis["candles"],
        structure,
        {"valid": False},
        {"valid": False},
        {"valid": False},
        {"valid": False, "quality": "LOW"},
        {"valid": False, "filled": False},
        # The confluence engine reads direction keys even on an
        # invalid row; a bare {"valid": False} raises KeyError.
        {
            "valid": False,
            "direction": "BUY",
            "score": 0,
            "quality": "LOW",
            "buy_side": False,
            "sell_side": False,
        },
        # The narrative engine reads `zone` even on an invalid row.
        {"valid": False, "zone": "NEUTRAL"},
        {"valid": False},
        {"valid": False},
        trade_mode="SCALP",
        backtest=True,
    )
    assert decision["trade_candidate"]["side"] not in ("BUY", "SELL")
    assert FUNNEL.get("leverage_clamped_to_ceiling", 0) == before
