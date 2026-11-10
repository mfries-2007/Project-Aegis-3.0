"""Reversion tape veto + research-roster override (2026-11-03).

Two rules are covered here, both of them about a round measuring what it
claims to measure:

1. ``AEGIS_REVERSION_MAX_ADX`` must actually REFUSE a counter-trend fade.
   The scorer only subtracts points for a trending tape, so without this
   veto a large stretch buys admission into an ADX-40 trend.
2. ``AEGIS_RESEARCH_STRATEGIES`` must select the roster a round names.
   It was documented for weeks but never read by the gate, so every
   "reversion" round silently measured the symbol's trend book instead.
"""

from __future__ import annotations

import pytest

from config.strategy_config import is_strategy_enabled
from decision.reversion_confidence import ReversionAuthority


def _analysis(adx):
    return {
        "indicators": {
            "close": 1.0,
            "atr14": 0.0026,
            "rsi14": 25.0,
            "adx14": adx,
            "vwap": 1.006,
            "bollinger": {"lower": 1.001, "upper": 1.010, "middle": 1.005},
            "macd": {"histogram": 0.1, "histogram_prev": 0.05},
        }
    }


def _evaluate(adx):
    return ReversionAuthority().evaluate(
        _analysis(adx), "XRP VWAP Reversion", "BUY"
    )


def test_veto_is_off_by_default(monkeypatch):
    monkeypatch.delenv("AEGIS_REVERSION_MAX_ADX", raising=False)
    monkeypatch.setenv("AEGIS_REVERSION_MIN_SCORE", "45")

    result = _evaluate(40)

    assert result["max_adx"] is None
    assert result["tape_veto"] is False
    assert result["admissible"] is True


def test_veto_refuses_a_trending_tape(monkeypatch):
    monkeypatch.setenv("AEGIS_REVERSION_MAX_ADX", "28")
    monkeypatch.setenv("AEGIS_REVERSION_MIN_SCORE", "45")

    trending = _evaluate(40)
    calm = _evaluate(18)

    assert trending["tape_veto"] is True
    assert trending["admissible"] is False
    # The score itself is untouched: the veto is a refusal, not a
    # re-scoring, so the funnel can still show how strong the setup was.
    assert trending["score"] >= 45
    assert calm["tape_veto"] is False
    assert calm["admissible"] is True


def test_veto_threshold_is_inclusive(monkeypatch):
    monkeypatch.setenv("AEGIS_REVERSION_MAX_ADX", "28")
    monkeypatch.setenv("AEGIS_REVERSION_MIN_SCORE", "45")

    assert _evaluate(28)["tape_veto"] is True
    assert _evaluate(27.9)["tape_veto"] is False


def test_research_roster_selects_only_the_named_strategies(monkeypatch):
    monkeypatch.setenv(
        "AEGIS_RESEARCH_STRATEGIES",
        "VWAP Reversion,XRP RSI Reversion",
    )
    monkeypatch.delenv("AEGIS_FORCE_ALL_STRATEGIES", raising=False)

    assert is_strategy_enabled("XRPUSD", "VWAP Reversion", "SWING") is True
    assert is_strategy_enabled("XRPUSD", "RSI Reversion", "SWING") is True
    # Logged in the round, but not in the roster: must not run.
    assert (
        is_strategy_enabled("XRPUSD", "Donchian Breakout", "SWING") is False
    )


def test_research_roster_beats_the_live_static_config(monkeypatch):
    """A roster entry the live book retired still runs in a round.

    The static config encodes the LIVE book's retirements and the nightly
    pause snapshot encodes its evidence. Neither describes a research
    hypothesis, and letting them veto one is how a reversion round ended
    up measuring the trend roster.
    """

    monkeypatch.setenv("AEGIS_RESEARCH_STRATEGIES", "BB RSI Reversion")
    monkeypatch.delenv("AEGIS_FORCE_ALL_STRATEGIES", raising=False)

    assert (
        is_strategy_enabled(
            "XRPUSD",
            "BB RSI Reversion",
            "SWING",
            paused={"BB RSI Reversion"},
        )
        is True
    )


def test_no_research_roster_leaves_the_live_gate_alone(monkeypatch):
    monkeypatch.delenv("AEGIS_RESEARCH_STRATEGIES", raising=False)
    monkeypatch.delenv("AEGIS_FORCE_ALL_STRATEGIES", raising=False)

    # Nothing paused, and a name the static config does not enable.
    assert (
        is_strategy_enabled("XRPUSD", "Not A Real Strategy", "SWING", paused=set())
        is False
    )
