"""PerformanceRisk must not punish a store that holds no trades yet.

`PerformanceRisk.calculate` read its win rate with

    winrate = stats.get("win_rate", 50)

and the default looked like a sane neutral value. It is not: a dict
default only applies when the key is ABSENT, and `TradeStatistics.
summary()` always RETURNS `win_rate` - set to 0 whenever the store
holds no closed trades. So an empty store produced a 0% win rate and
took the full 30-point penalty plus a "Poor win rate" reason.

Measured on real BTCUSD SCALP bars, "Poor win rate" fired on 900/900 —
every single bar, for the whole of a fresh install.

These tests pin the distinction that matters: no evidence is neutral,
bad evidence is penalised.
"""

from decision.risk.performance_risk import PerformanceRisk


def _stats(**overrides):
    base = {
        "wins": 0,
        "losses": 0,
        "win_rate": 0,
        "loss_streak": 0,
    }
    base.update(overrides)
    return base


def test_empty_store_is_neutral_not_penalised():
    result = PerformanceRisk().calculate(_stats())
    assert result["score"] == 0, (
        "an empty trade store has no performance evidence; it must not "
        "cost 30 points"
    )
    assert "Poor win rate" not in result["reasons"], (
        f"empty store produced {result['reasons']}"
    )


def test_missing_win_rate_key_is_still_neutral():
    result = PerformanceRisk().calculate({"loss_streak": 0})
    assert result["score"] == 0
    assert result["reasons"] == []


def test_genuinely_poor_record_is_still_penalised():
    """The fix must not neuter the gate it was meant to protect."""
    result = PerformanceRisk().calculate(
        _stats(wins=2, losses=8, win_rate=20.0)
    )
    assert result["score"] >= 30
    assert "Poor win rate" in result["reasons"]


def test_middling_record_scores_partially():
    result = PerformanceRisk().calculate(
        _stats(wins=5, losses=5, win_rate=50.0)
    )
    assert result["score"] == 15
    assert "Poor win rate" not in result["reasons"]


def test_good_record_scores_nothing():
    result = PerformanceRisk().calculate(
        _stats(wins=8, losses=2, win_rate=80.0)
    )
    assert result["score"] == 0
    assert result["reasons"] == []


def test_zero_win_rate_with_real_trades_is_penalised():
    """0% win rate from 10 REAL losses must still be the worst case.

    This is the case the fix must NOT rescue: the trades exist, the
    record is genuinely terrible.
    """
    result = PerformanceRisk().calculate(
        _stats(wins=0, losses=10, win_rate=0.0)
    )
    assert result["score"] >= 30
    assert "Poor win rate" in result["reasons"]


def test_loss_streak_still_scores_independently():
    result = PerformanceRisk().calculate(
        _stats(wins=1, losses=1, win_rate=50.0, loss_streak=3)
    )
    assert result["score"] == 15 + 15
    assert any("3 consecutive losses" in r for r in result["reasons"])


def test_real_summary_output_is_neutral_on_a_fresh_store():
    """End-to-end: the actual TradeStatistics a fresh install produces."""
    from decision.statistics.trade_statistics import TradeStatistics

    summary = TradeStatistics().summary()
    assert summary["win_rate"] == 0, "precondition: summary reports 0"
    result = PerformanceRisk().calculate(summary)
    assert result["score"] == 0, (
        "the real empty-store summary must not be treated as a 0% "
        f"win rate, got {result}"
    )
