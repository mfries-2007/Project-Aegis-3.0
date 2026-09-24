"""Phase 10 statistical validation: Wilson bounds, gates, grouping."""

import math
import statistics

from learning.statistical_validation import (
    CONFIDENCE_Z,
    POWER_Z,
    build_statistical_validation,
    evidence_power,
    minimum_detectable_expectancy,
    minimum_detectable_win_rate,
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


def _full_record(pnl, entry, stop, target, exit_price, closed_at, fees=0.0):
    return {
        "strategy": "Pullback",
        "regime": "TRENDING_BULL",
        "source": "PAPER_SYSTEM",
        "symbol": "BTCUSD",
        "session": "SWING",
        "timeframe": "1m",
        "entry": entry,
        "stop_loss": stop,
        "take_profit": target,
        "exit_price": exit_price,
        "quantity": 0.001,
        "pnl": pnl,
        "fees": fees,
        "closed_at": closed_at,
    }


def test_group_statistics_planned_versus_achieved_and_drawdown():
    from learning.statistical_validation import group_statistics

    entries = [
        # planned 2R win captured exactly at target
        _full_record(10.0, 100.0, 90.0, 120.0, 120.0,
                     "2026-09-01T10:00:00", fees=1.0),
        # loss stopped out (planned 2R)
        _full_record(-5.0, 100.0, 90.0, 120.0, 90.0,
                     "2026-09-02T10:00:00", fees=1.0),
        # second consecutive loss
        _full_record(-5.0, 100.0, 90.0, 120.0, 90.0,
                     "2026-09-03T10:00:00", fees=1.0),
    ]
    stats = group_statistics(entries)

    assert stats["planned_rr"] == 2.0
    assert stats["achieved_rr"] == 2.0  # mean win 10 / mean loss 5
    assert stats["average_win"] == 10.0
    assert stats["average_loss"] == -5.0
    # Efficiency: target exit +1.0, stop exits -0.5 each → mean 0.0
    assert stats["exit_efficiency"] == 0.0
    assert stats["fee_drag_pct"] > 0
    assert stats["max_drawdown_units"] == 10.0  # +10 peak, then -5, -5
    assert stats["max_losing_streak"] == 2
    # No record carries an intended price: honest absence, not a zero.
    assert stats["slippage_bps"] is None
    assert stats["slippage_samples"] == 0
    assert "intended entry price" in stats["slippage_note"]


def test_group_statistics_averages_recorded_slippage():
    """Records carrying entry_slippage_bps feed the mean; records
    without one are excluded rather than treated as zero slippage."""
    from learning.statistical_validation import group_statistics

    base = dict(
        _full_record(10.0, 100.0, 90.0, 120.0, 120.0,
                     "2026-09-01T10:00:00"),
    )
    slipped = dict(base, entry_slippage_bps=8.3)
    slipped2 = dict(base, entry_slippage_bps=1.7)
    clean = dict(base, entry_slippage_bps=None)
    stats = group_statistics([slipped, slipped2, clean])

    assert stats["slippage_bps"] == 5.0
    assert stats["slippage_samples"] == 2


def test_report_includes_symbol_timeframe_session_cuts():
    records = [
        _full_record(10.0, 100.0, 90.0, 120.0, 120.0,
                     "2026-09-01T10:00:00"),
        dict(
            _full_record(-5.0, 100.0, 90.0, 120.0, 90.0,
                         "2026-09-02T10:00:00"),
            symbol="ETHUSD",
            session="SCALP",
            timeframe="5m",
        ),
    ]
    report = build_statistical_validation(records)

    cuts = report["cuts"]
    assert set(cuts) == {"by_symbol", "by_timeframe", "by_session"}
    assert cuts["by_symbol"]["BTCUSD"]["trades"] == 1
    assert cuts["by_symbol"]["ETHUSD"]["net_pnl"] == -5.0
    assert cuts["by_timeframe"]["5m"]["win_rate"] == 0.0
    assert cuts["by_session"]["SCALP"]["sample_progress"] == "1/30"
    assert "planned_rr" in cuts["by_symbol"]["BTCUSD"]


# ---------------------------------------------------------------
# Evidence power: what the sample can actually prove
# ---------------------------------------------------------------


def test_detectable_win_rate_shrinks_with_sample():
    """Power arithmetic: ~22 points at 41 trades, ~7 at 400. This is the
    number that stops a 53% win-rate ledger from reading as an edge."""
    assert 21.0 < minimum_detectable_win_rate(41) < 23.0
    assert 13.0 < minimum_detectable_win_rate(100) < 15.0
    assert 6.0 < minimum_detectable_win_rate(400) < 8.0
    assert minimum_detectable_win_rate(400) < minimum_detectable_win_rate(41)


def test_detectable_win_rate_matches_closed_form():
    expected = (CONFIDENCE_Z + POWER_Z) * math.sqrt(0.25 / 64) * 100
    assert abs(
        minimum_detectable_win_rate(64) - expected
    ) < 0.01


def test_detectable_expectancy_uses_observed_spread():
    pnls = [1.0] * 20 + [-1.0] * 21
    # Independent reference: z-sum x sample stdev / sqrt(n), stdlib stdev.
    expected = (
        (CONFIDENCE_Z + POWER_Z)
        * statistics.stdev(pnls)
        / math.sqrt(len(pnls))
    )
    assert abs(minimum_detectable_expectancy(pnls) - expected) < 1e-6
    # A flat ledger cannot prove anything about its mean.
    assert minimum_detectable_expectancy([2.0, 2.0, 2.0]) is None


def test_power_helpers_fail_open_on_empty_input():
    assert minimum_detectable_win_rate(0) is None
    assert minimum_detectable_expectancy([]) is None
    assert evidence_power([])["trades"] == 0


def test_report_carries_evidence_power_for_every_run():
    records = [
        _full_record(10.0, 100.0, 90.0, 120.0, 120.0,
                     "2026-09-01T10:00:00"),
        dict(
            _full_record(-5.0, 100.0, 90.0, 120.0, 90.0,
                         "2026-09-02T10:00:00"),
            symbol="ETHUSD",
        ),
    ]
    report = build_statistical_validation(records)
    power = report["evidence_power"]
    assert power["trades"] == 2
    assert power["detectable_win_rate_points"] is not None
    assert "only prove" in power["note"]
