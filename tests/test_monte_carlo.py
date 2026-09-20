from backtesting.monte_carlo import run_monte_carlo


def test_monte_carlo_is_reproducible_and_reports_observed_path():
    trades = [{"pnl": pnl} for pnl in (10, -4, 8, -3, 2, -1, 5, -2, 4, -1)]
    first = run_monte_carlo(trades, simulations=200, seed=7)
    second = run_monte_carlo(trades, simulations=200, seed=7)

    assert first == second
    assert first["sufficient"]
    assert first["observed"]["ending_pnl"] == 18
    assert 0 <= first["ending_pnl"]["probability_negative"] <= 1


def test_monte_carlo_handles_empty_and_small_samples():
    assert not run_monte_carlo([])["sufficient"]
    report = run_monte_carlo([{"pnl": 1}, {"pnl": -1}], simulations=10)
    assert not report["sufficient"]
    assert "insufficient" in report["note"]
