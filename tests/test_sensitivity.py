"""Sensitivity map: grid sweep, DSR wiring, stability share, printout."""
from backtesting.sensitivity import print_sensitivity, sensitivity_map


def _window(n=400, base=64000.0, drift=12.0, noise=8.0, seed=3):
    import random

    rng = random.Random(seed)
    candles = []
    price = base
    for i in range(n):
        open_ = price
        close = open_ + drift + rng.gauss(0, noise)
        candles.append(
            {
                "time": i * 60,
                "open": open_,
                "high": max(open_, close) + rng.random() * noise,
                "low": min(open_, close) - rng.random() * noise,
                "close": close,
                "volume": 100.0,
            }
        )
        price = close
    return candles


def test_map_runs_full_grid_and_reports_stability():
    report = sensitivity_map(_window(), "BTCUSD")
    assert report["sufficient"]
    assert len(report["cells"]) == 25  # 5 x 5 grid
    assert 0.0 <= report["stability_share"] <= 100.0
    assert report["best_cell"] is not None
    # Every cell must carry the honest per-cell stats.
    cell = report["cells"][0]
    for key in ("atr_mult", "tp_r", "trades", "pnl", "win_rate"):
        assert key in cell


def test_best_cell_is_the_max_pnl_cell():
    report = sensitivity_map(_window(), "BTCUSD")
    best_pnl = max(c["pnl"] for c in report["cells"])
    assert report["best_cell"]["pnl"] == best_pnl


def test_best_cell_dsr_uses_full_grid_as_trial_set():
    report = sensitivity_map(_window(), "BTCUSD")
    dsr = report["best_cell_dsr"]
    assert dsr is not None
    if dsr["sufficient"]:
        assert dsr["trials"] == 25


def test_trending_window_beats_choppy_window_on_stability():
    # A strongly trending window should sustain more profitable cells
    # than a pure-noise window of the same length.
    trend = sensitivity_map(_window(n=600, drift=25.0, noise=6.0), "BTCUSD")
    chop = sensitivity_map(_window(n=600, drift=0.0, noise=6.0, seed=9), "BTCUSD")
    assert trend["stability_share"] > chop["stability_share"]


def test_deterministic_for_same_window():
    first = sensitivity_map(_window(), "BTCUSD")
    second = sensitivity_map(_window(), "BTCUSD")
    assert first["cells"] == second["cells"]
    assert first["best_cell"] == second["best_cell"]


def test_printout_survives_empty_report(capsys):
    print_sensitivity({"sufficient": False})
    print_sensitivity(None)
    out = capsys.readouterr().out
    assert "not available" in out


def test_printout_marks_best_cell(capsys):
    report = sensitivity_map(_window(), "BTCUSD")
    print_sensitivity(report)
    out = capsys.readouterr().out
    assert "PARAMETER SENSITIVITY MAP" in out
    assert "Best cell" in out
    assert "Stability" in out
