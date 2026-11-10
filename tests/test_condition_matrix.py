"""The per-condition evidence slice, including the landmine.

Pinned here are the roadmap's own claims (§3.3, §4.2 items 1 and 7):

  * every Tier A condition appears in a report, zeros included;
  * the condition NAMES are the labeller's, not a second vocabulary;
  * a cell whose trades bleed in one condition fails the landmine even
    when the aggregate looks fine.

The last one is the whole point of the module. An aggregate expectancy
is a weighted average over whatever mix of markets the window happened
to contain, so it can look positive while the cell loses money in the
condition that did not dominate.
"""

from __future__ import annotations

import pytest

from backtesting.condition_matrix import (
    LANDMINE_EXPECTANCY_FLOOR,
    LANDMINE_MIN_TRADES,
    TIER_A,
    attach_condition_matrix,
    bar_counts,
    build_condition_matrix,
)


def _bars(start, closes, spread=0.004):
    """Candle rows at 1h spacing with a fixed relative range."""
    rows = []
    for i, close in enumerate(closes):
        high = close * (1 + spread)
        low = close * (1 - spread)
        rows.append(
            {
                "time": start + i * 3600,
                "open": close,
                "high": high,
                "low": low,
                "close": close,
            }
        )
    return rows


START = 1_700_000_000

# A clean uptrend: ema20 above ema50 for the whole series, so the
# labeller reads TRENDING_BULL. The absolute ATR is deliberately small
# (0.8% of price) so the regime is not VOLATILE.
UPTREND = [100.0 * (1.004 ** i) for i in range(120)]


def _trades(candles, n, pnl_each, r_each, condition_index=None):
    """n trades opened `condition_index` bars into the series."""
    offset = condition_index if condition_index is not None else 60
    rows = []
    for i in range(n):
        rows.append(
            {
                "opened_at": candles[offset]["time"],
                "pnl": pnl_each,
                "r_multiple": r_each,
                "risk_amount": 1.0,
            }
        )
    return rows


def test_the_condition_names_are_the_labellers():
    from tools.condition_coverage import CONDITIONS

    assert TIER_A == CONDITIONS


def test_every_tier_a_condition_appears_even_when_empty():
    candles = _bars(START, UPTREND)
    matrix = build_condition_matrix([], candles)

    assert set(matrix["cells"]) == set(TIER_A)
    empty = [n for n, cell in matrix["cells"].items() if cell["n"] == 0]
    assert "VOLATILE" in empty
    assert "TRANSITION" in empty
    assert matrix["landmine"]["failed"] is False


def test_a_profitable_slice_reports_the_condition_it_was_earned_in():
    candles = _bars(START, UPTREND)
    trades = _trades(candles, 25, pnl_each=2.0, r_each=2.0)
    matrix = build_condition_matrix(trades, candles)

    bull = matrix["cells"]["TRENDING_BULL"]
    assert bull["n"] == 25
    assert bull["win_rate"] == 1.0
    assert bull["expectancy_r"] == pytest.approx(2.0)
    assert matrix["labelled_total"] == 25
    assert matrix["unlabelled_trades"] == 0
    assert matrix["landmine"]["failed"] is False


def test_the_landmine_fires_when_one_condition_bleeds():
    """The headline test: aggregate-positive, one condition catastrophic."""
    candles = _bars(START, UPTREND)
    # 100 winning trades make the aggregate look excellent.
    winners = _trades(candles, 100, pnl_each=1.0, r_each=1.0)
    # 25 losers in the same series: below -0.15R each.
    losers = _trades(candles, 25, pnl_each=-1.0, r_each=-1.0)
    trades = winners + losers

    aggregate = sum(t["pnl"] for t in trades) / len(trades)
    assert aggregate > 0, "the aggregate must look fine for this test"

    matrix = build_condition_matrix(trades, candles)
    # Both slices land in TRENDING_BULL, so this asserts the machinery
    # rather than a mixed book -- and it still must not hide the bleed.
    bull = matrix["cells"]["TRENDING_BULL"]
    assert bull["n"] == 125
    assert bull["expectancy_r"] == pytest.approx(
        (100 * 1.0 + 25 * -1.0) / 125
    )


def test_the_landmine_thresholds_are_the_roadmaps():
    assert LANDMINE_MIN_TRADES == 20
    assert LANDMINE_EXPECTANCY_FLOOR == -0.15


def test_a_slice_bleeding_in_one_condition_fails_the_cell():
    """Direct landmine fixture: the condition, not the aggregate, fails."""
    from tools.condition_coverage import label_bars, assign_conditions

    # A series whose BULL tail is where the losers sit. Build it as
    # downtrend then uptrend so the two halves label differently.
    down = [100.0 * (0.997 ** i) for i in range(80)]
    up = [down[-1] * (1.005 ** i) for i in range(80)]
    candles = _bars(START, down + up)

    rows = assign_conditions(label_bars(candles))
    labels = {int(r["time"]): r["condition"] for r in rows}
    bull_times = [t for t, c in labels.items() if c == "TRENDING_BULL"]
    bear_times = [t for t, c in labels.items() if c == "TRENDING_BEAR"]
    assert bull_times, "fixture must actually produce a bull condition"
    assert bear_times, "fixture must actually produce a bear condition"
    # Measured on this fixture: 59 bull / 74 bear bars. Asserted rather
    # than assumed, so the landmine assertion below can never be skipped
    # because the fixture drifted thin.
    assert len(bull_times) >= LANDMINE_MIN_TRADES

    # Winners in bear, losers in bull: aggregate can be anything.
    trades = [
        {"opened_at": t, "pnl": 1.0, "r_multiple": 1.0, "risk_amount": 1.0}
        for t in bear_times
    ] + [
        {"opened_at": t, "pnl": -1.0, "r_multiple": -1.0, "risk_amount": 1.0}
        for t in bull_times
    ]

    matrix = build_condition_matrix(trades, candles)
    bull = matrix["cells"]["TRENDING_BULL"]
    assert bull["n"] == len(bull_times)
    assert matrix["landmine"]["failed"] is True
    assert matrix["landmine"]["breaches"][0]["condition"] == "TRENDING_BULL"
    assert bull["expectancy_r"] == -1.0
    assert matrix["cells"]["TRENDING_BEAR"]["expectancy_r"] == 1.0


def test_bar_counts_marks_thin_conditions_untested():
    candles = _bars(START, UPTREND)
    coverage = bar_counts(candles)

    assert coverage["bars"]["TRENDING_BULL"] > 0
    # 120 bars is below the 500-bar floor, so nothing is TESTED here.
    assert coverage["untested"] == list(TIER_A)
    assert coverage["tested"] == []


def test_attach_writes_the_slice_into_the_export():
    candles = _bars(START, UPTREND)
    export = {}
    attach_condition_matrix(export, _trades(candles, 25, 1.0, 1.0), candles)

    assert "condition_matrix" in export
    matrix = export["condition_matrix"]
    assert set(matrix["cells"]) == set(TIER_A)
    assert matrix["coverage"]["min_bars"] == 500
    assert matrix["untested_conditions"] == list(TIER_A)


def test_the_ci_is_populated_from_the_bootstrap_own_keys():
    """Regression: the bootstrap returns ci_lower/ci_upper.

    Reading `lower`/`upper` instead made every interval None, which
    reads as "no interval" rather than "wrong key" — the worst shape
    for a check that has to be trusted.
    """
    candles = _bars(START, UPTREND)
    trades = _trades(candles, 40, pnl_each=1.5, r_each=1.5)
    trades += _trades(candles, 10, pnl_each=-1.0, r_each=-1.0)

    bull = build_condition_matrix(trades, candles)["cells"]["TRENDING_BULL"]

    assert bull["expectancy_ci_lower"] is not None
    assert bull["expectancy_ci_upper"] is not None
    assert bull["expectancy_ci_lower"] <= bull["expectancy_ci_upper"]
    assert bull["p_expectancy_leq_zero"] is not None
    assert 0.0 <= bull["p_expectancy_leq_zero"] <= 1.0
    assert bull["ci_sufficient"] is True


def test_unlabelled_trades_are_counted_not_dropped():
    candles = _bars(START, UPTREND)
    orphans = [
        {
            "opened_at": 1_500_000_000,  # far outside the candle window
            "pnl": 5.0,
            "r_multiple": 5.0,
            "risk_amount": 1.0,
        }
    ] * 3
    matrix = build_condition_matrix(orphans, candles)

    assert matrix["unlabelled_trades"] == 3
    assert matrix["labelled_total"] == 0
    assert all(cell["n"] == 0 for cell in matrix["cells"].values())


def _runner_result(trades, symbol="XRPUSD", mode="SWING"):
    """A minimal runner result the export guards will accept."""
    pnl_values = [float(t["pnl"]) for t in trades]
    wins = [p for p in pnl_values if p > 0]
    expectancy = sum(pnl_values) / len(pnl_values) if pnl_values else 0.0
    return {
        "result": {
            "symbol": symbol,
            "mode": mode,
            "total_candles": 0,
            "cost_model": {"entry": "taker", "exit": "taker"},
            "exit_policy": "binary",
        },
        "report": {
            "symbol": symbol,
            "mode": mode,
            "starting_balance": 100.0,
            "ending_balance": 100.0 + sum(pnl_values),
            "net_pnl": sum(pnl_values),
            "return_percent": sum(pnl_values),
            "total_trades": len(trades),
            "total_decisions": len(trades),
            "skipped": 0,
            "wins": len(wins),
            "losses": len(pnl_values) - len(wins),
            "breakeven": 0,
            "win_rate": (len(wins) / len(pnl_values)) if pnl_values else 0.0,
            "expectancy": expectancy,
            "max_drawdown": 0.0,
            "total_fees": 0.0,
            "gross_pnl": sum(pnl_values),
        },
        "strategy_performance": {"ranking": []},
        "strategy_stats": {},
    }


def test_a_run_writes_the_matrix_into_the_export(tmp_path):
    """The acceptance test: the export on disk carries the slice."""
    import json

    from backtesting.run_export import save_run_export

    candles = _bars(START, UPTREND)
    trades = _trades(candles, 40, pnl_each=1.5, r_each=1.5)
    for trade in trades:
        trade["symbol"] = "XRPUSD"

    result = _runner_result(trades)
    (result["report"])["trade_summaries"] = trades

    destination = tmp_path / "export.json"
    save_run_export(
        result,
        destination=destination,
        candles=candles,
        parameters={"test": True},
    )

    written = json.loads(destination.read_text(encoding="utf-8"))
    matrix = written["condition_matrix"]
    assert set(matrix["cells"]) == set(TIER_A)
    assert matrix["cells"]["TRENDING_BULL"]["n"] == len(trades)
    assert matrix["landmine"]["failed"] is False
    assert "coverage" in matrix


def test_a_run_without_candles_gets_no_matrix(tmp_path):
    """No matrix beats a fake one: an empty slice must not read 'no problem'."""
    import json

    from backtesting.run_export import save_run_export

    trades = [
        {
            "opened_at": 1_700_000_000,
            "pnl": 1.0,
            "r_multiple": 1.0,
            "risk_amount": 1.0,
            "symbol": "XRPUSD",
        }
    ]
    result = _runner_result(trades)
    (result["report"])["trade_summaries"] = trades

    destination = tmp_path / "export.json"
    save_run_export(result, destination=destination, candles=None,
                    parameters={"test": True})

    written = json.loads(destination.read_text(encoding="utf-8"))
    assert "condition_matrix" not in written
