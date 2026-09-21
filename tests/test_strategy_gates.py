"""Pre-registered strategy gates: thresholds, verdict ladder, honesty."""
from decision.strategy_gates import (
    INSUFFICIENT,
    KEEP,
    MIN_PF,
    MIN_SAMPLE_FOR_VERDICT,
    REPAIR,
    RETIRE,
    evaluate_gates,
)


def _stats(**overrides):
    base = {
        "trades": 50,
        "win_rate_pct": 30.0,
        "profit_factor": 1.2,
        "average_r": 0.10,
        "total_pnl": 12.0,
        "gross_pnl": 20.0,
        "total_fees": 4.0,
    }
    base.update(overrides)
    return base


def test_healthy_strategy_keeps():
    report = evaluate_gates(_stats())
    assert report["verdict"] == KEEP
    assert report["violated"] == []


def test_below_min_sample_never_gets_a_verdict():
    report = evaluate_gates(_stats(trades=5, profit_factor=0.1, win_rate_pct=0.0))
    assert report["verdict"] == INSUFFICIENT
    assert report["violated"] == []
    assert any("collect evidence" in action for action in report["actions"])


def test_pf_below_floor_retires():
    report = evaluate_gates(_stats(profit_factor=MIN_PF - 0.01))
    assert report["verdict"] == RETIRE
    assert any("edge absent" in v for v in report["violated"])
    assert any("remove" in a for a in report["actions"])


def test_pf_in_repair_band_repairs():
    report = evaluate_gates(_stats(profit_factor=0.8))
    assert report["verdict"] == REPAIR


def test_structural_negative_r_with_absent_pf_retires():
    report = evaluate_gates(
        _stats(profit_factor=0.3, average_r=-0.5)
    )
    assert report["verdict"] == RETIRE
    assert any("structurally negative" in v for v in report["violated"])


def test_low_win_rate_violates_but_not_alone_retires():
    report = evaluate_gates(_stats(win_rate_pct=10.0, profit_factor=0.9))
    assert any("WR" in v for v in report["violated"])
    assert report["verdict"] == REPAIR  # repair band PF + WR violation


def test_fee_share_over_max_is_a_violation():
    report = evaluate_gates(
        _stats(gross_pnl=10.0, total_fees=8.0, profit_factor=0.9)
    )
    assert any("broker is the edge" in v for v in report["violated"])
    assert report["gates"]["observed_fee_share_pct"] > 60.0


def test_fee_share_zero_when_no_fees():
    report = evaluate_gates(_stats(total_fees=0.0))
    assert report["gates"]["observed_fee_share_pct"] == 0.0


def test_none_stats_are_tolerated():
    report = evaluate_gates(
        _stats(trades=30, profit_factor=None, average_r=None, win_rate_pct=None)
    )
    # No numeric gates can fire; the strategy simply keeps with no data.
    assert report["verdict"] == KEEP
    assert report["violated"] == []


def test_boundary_exactly_at_floor_is_repair_not_retire():
    report = evaluate_gates(_stats(profit_factor=MIN_PF))
    assert report["verdict"] == REPAIR


def test_actions_always_present():
    for stats in (_stats(), _stats(trades=3), _stats(profit_factor=0.2)):
        report = evaluate_gates(stats)
        assert report["actions"]
