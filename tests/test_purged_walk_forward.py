from backtesting.fold_walk_forward import run_walk_forward


def _trade(index, opened, closed):
    return {
        "strategy": "Test",
        "pnl": 1,
        "opened_at": opened,
        "closed_at": closed,
    }


def test_purge_and_embargo_remove_training_trades_near_oos_boundary():
    trades = [
        _trade(0, 0, 5),
        _trade(1, 10, 15),
        _trade(2, 20, 25),
        _trade(3, 30, 35),
        _trade(4, 40, 45),
        _trade(5, 50, 55),
    ]
    report = run_walk_forward(
        trades,
        folds=3,
        purge_duration=5,
        embargo_duration=5,
    )

    assert report["parameters"]["purge_duration"] == 5
    assert report["parameters"]["embargo_duration"] == 5
    assert report["parameters"]["removed_by_fold"]["2"] >= 1
    assert report["parameters"]["removed_by_fold"]["3"] >= 1
    assert report["fold_table"][1]["is"]["trades"] < 2
