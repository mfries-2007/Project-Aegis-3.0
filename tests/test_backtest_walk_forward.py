"""Backtest walk-forward, regime tagging, and evidence comparison tests."""

from backtesting.evidence_comparison import (
    _agreement,
    compare_evidence,
)
from backtesting.fold_walk_forward import (
    attach_regimes,
    run_walk_forward,
)


def trade(index, strategy="Pullback", regime="TRENDING_BULL", pnl=None):
    pnl = pnl if pnl is not None else (10.0 if index % 2 else -4.0)
    return {
        "signal_id": f"BT-{index}",
        "strategy": strategy,
        "side": "BUY",
        "pnl": pnl,
        "opened_at": index * 60,
        "closed_at": index * 60 + 300,
    }


def decisions_for(trades, regime_by_time):
    return [
        {"time": trade["opened_at"], "decision": {"market_state": regime_by_time}}
        for trade in trades
    ]


def test_attach_regimes_from_decision_snapshots():
    trades = [trade(0), trade(1)]
    decisions = decisions_for(trades, "TRENDING_BULL")
    tagged = attach_regimes(trades, decisions)
    assert all(t["regime"] == "TRENDING_BULL" for t in tagged)
    # Missing snapshots degrade to "unknown", never dropped.
    untagged = attach_regimes([trade(5)], [])
    assert untagged[0]["regime"] == "unknown"


def test_walk_forward_folds_are_chronological():
    trades = [trade(index) for index in range(12)]
    report = run_walk_forward(trades, folds=3)
    assert report["sufficient"]
    assert len(report["fold_table"]) == 3
    # First fold has no in-sample history.
    assert report["fold_table"][0]["is"] is None
    # Later folds see strictly more history.
    sizes = [row["is"]["trades"] for row in report["fold_table"][1:]]
    assert sizes == sorted(sizes)
    # All trades accounted for across OOS slices.
    assert sum(row["oos"]["trades"] for row in report["fold_table"]) == 12


def test_walk_forward_regime_rows_join_paper_keys():
    trades = [trade(index) for index in range(12)]
    decisions = decisions_for(trades, "RANGING")
    report = run_walk_forward(trades, folds=3, decisions=decisions)
    keys = set()
    for row in report["fold_table"]:
        keys.update(row["oos_regimes"])
    assert keys == {"Pullback|RANGING"}


def test_walk_forward_insufficient_data_is_honest():
    report = run_walk_forward([trade(0), trade(1), trade(2)], folds=3)
    assert not report["sufficient"]
    assert "insufficient" in report["note"]


def test_agreement_matrix():
    assert _agreement("POSITIVE", "POSITIVE") == "BOTH POSITIVE"
    assert _agreement("POSITIVE", "NEGATIVE") == "CONFLICTING"
    assert _agreement("NO DATA", "POSITIVE") == "INSUFFICIENT DATA"
    assert _agreement("LOW SAMPLE", "POSITIVE") == "INSUFFICIENT DATA"
    assert _agreement("NEGATIVE", "NEGATIVE") == "BOTH NEGATIVE"


def test_compare_evidence_joins_backtest_and_paper():
    trades = [trade(index) for index in range(12)]
    decisions = decisions_for(trades, "TRENDING_BULL")
    backtest_report = run_walk_forward(trades, folds=3, decisions=decisions)
    paper_evidence = {
        "groups": {
            "Pullback|TRENDING_BULL": {
                "trades": 40,
                "win_rate": 77.5,
                "expectancy": 2.5,
            },
            "Breakout|RANGING": {
                "trades": 35,
                "win_rate": 30.0,
                "expectancy": -1.0,
            },
        }
    }
    comparison = compare_evidence(backtest_report, paper_evidence, minimum=3)
    rows = {row["strategy_regime"]: row for row in comparison["rows"]}
    # Present on both sides, both positive -> BOTH POSITIVE.
    assert rows["Pullback|TRENDING_BULL"]["agreement"] == "BOTH POSITIVE"
    # Backtest side missing -> INSUFFICIENT DATA.
    assert rows["Breakout|RANGING"]["agreement"] == "INSUFFICIENT DATA"
    # Paper-only key still appears (never silently dropped).
    assert comparison["summary"]["strategy_regimes"] == len(comparison["rows"])


def test_compare_evidence_reports_backtest_note():
    backtest_report = run_walk_forward([trade(0)], folds=3)
    comparison = compare_evidence(backtest_report, {"groups": {}})
    assert comparison["summary"]["insufficient_backtest_data"]
    assert comparison["summary"]["backtest_note"]
