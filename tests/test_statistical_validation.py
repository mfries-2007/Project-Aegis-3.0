"""Phase 10 statistical validation: Wilson bounds, gates, grouping."""

from learning.statistical_validation import (
    build_statistical_validation,
    wilson_lower_bound,
)


def record(strategy, regime, pnl, source="PAPER_SYSTEM"):
    return {
        "strategy": strategy,
        "regime": regime,
        "source": source,
        "pnl": pnl,
        "closed_at": f"2026-09-{1 + (abs(hash((strategy, regime, pnl))) % 28):02d}",
    }


def test_wilson_lower_bound_punishes_small_samples():
    # 5/5 = 100% raw, but the 95% lower bound must sit well below it.
    assert wilson_lower_bound(5, 5) < 60.0
    # 45/60 = 75% raw; the lower bound must drop under the target.
    assert wilson_lower_bound(45, 60) < 75.0
    # A genuinely strong large sample clears 75%.
    assert wilson_lower_bound(58, 60) > 75.0
    # Degenerate inputs are safe.
    assert wilson_lower_bound(0, 0) == 0.0


def test_empty_records_fail_all_gates():
    report = build_statistical_validation([])
    assert report["groups"] == {}
    assert report["out_of_sample"]["passed"] is False
    assert report["summary"]["trusted_groups"] == 0
    assert report["summary"]["any_group_trusted"] is False


def test_small_sample_group_is_untrusted_but_listed():
    records = [record("Pullback", "TRENDING_BULL", 10) for _ in range(5)]
    report = build_statistical_validation(records)
    group = report["groups"]["Pullback|TRENDING_BULL"]
    assert group["trades"] == 5
    # Sample gate fails; the group can never be trusted while OOS also fails.
    assert group["gates"]["minimum_sample"]["passed"] is False
    assert group["gates"]["minimum_sample"]["have"] == 5
    assert group["trusted"] is False


def test_unknown_grouping_preserved():
    records = [record(None, None, -5) for _ in range(3)]
    report = build_statistical_validation(records)
    assert "unknown|unknown" in report["groups"]


def test_oos_gate_reachable_with_sufficient_classified_data():
    # Enough two-class chronological data for the walk-forward to run:
    # the OOS gate may pass or fail on accuracy, but it must be decided.
    records = []
    for i in range(40):
        entry = record("Pullback", "TREND", 8.0 if i % 2 else -2.0)
        # Chronological dates so every fold's training slice holds
        # both classes (the folds split on closed_at order).
        entry["closed_at"] = f"2026-08-{1 + i:02d}T10:00:00"
        records.append(entry)
    report = build_statistical_validation(records)
    oos = report["out_of_sample"]
    assert oos["folds"] >= 2
    assert isinstance(oos["passed"], bool)


def test_report_is_serializable(tmp_path):
    import json

    records = [record("S", "R", 3.0)]
    report = build_statistical_validation(records)
    text = json.dumps(report, sort_keys=True)
    assert "trusted" in text
