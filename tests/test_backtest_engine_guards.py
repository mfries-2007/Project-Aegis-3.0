from backtesting.backtest_engine import BacktestEngine


def test_fee_efficiency_rejects_minimum_lot_loss_setup():
    engine = BacktestEngine(object())
    assert not engine._fee_efficient(
        "BUY",
        80008,
        79959.175,
        80130.0625,
        0.001,
    )


def test_fee_efficiency_accepts_setup_with_net_one_r_reward():
    engine = BacktestEngine(object())
    assert engine._fee_efficient(
        "BUY",
        100,
        90,
        120,
        1,
    )
