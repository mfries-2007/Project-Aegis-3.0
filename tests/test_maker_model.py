"""Maker-entry cost model (backtesting/maker_model.py).

The model re-costs REALIZED backtest trades under a stated fill-rate
assumption so we can compute the fill rate a cell would need before
spending two-three months of demo uptime measuring it
(docs/MAKER_ENTRY_EXPERIMENT.md).

These tests pin the two things that could quietly lie: the fee math,
and the two missed-rest policies.
"""

from config.instruments import fee_rate
from backtesting.maker_model import (
    FILL_RATE_GRID,
    MAKER_ONLY,
    TAKE_IF_CROSSED,
    economics,
    expected_pnl,
    parity_fill_rate,
    profit_fill_rate,
    sweep,
    trade_economics,
)


def _trade(gross, entry=100.0, exit_=100.0, qty=1.0, symbol="BTCUSD",
          strategy="Test"):
    return {
        "symbol": symbol,
        "strategy": strategy,
        "entry": entry,
        "exit": exit_,
        "quantity": qty,
        "gross_pnl": gross,
        "r_multiple": 1.0,
        "exit_reason": "TAKE PROFIT",
    }


# ---------------------------------------------------------------
# Fee math
# ---------------------------------------------------------------


def test_maker_fee_is_60pct_below_taker():
    """Delta: taker 0.05%, maker 0.02%, both GST-loaded."""
    taker = fee_rate("BTCUSD", "taker")
    maker = fee_rate("BTCUSD", "maker")
    assert maker < taker
    assert abs((1.0 - maker / taker) - 0.60) < 1e-9


def test_trade_economics_uses_instrument_rates():
    trade = _trade(gross=5.0, entry=100.0, exit_=110.0, qty=2.0)
    row = trade_economics(trade)
    assert abs(row["taker_entry_fee"] - 100.0 * 2.0 * fee_rate("BTCUSD", "taker")) < 1e-12
    assert abs(row["maker_entry_fee"] - 100.0 * 2.0 * fee_rate("BTCUSD", "maker")) < 1e-12
    assert row["maker_entry_fee"] < row["taker_entry_fee"]
    # The exit leg is NOT part of the lever and must stay taker.
    assert abs(row["exit_fee"] - 110.0 * 2.0 * fee_rate("BTCUSD", "taker")) < 1e-12


def test_re_costing_reproduces_the_recorded_taker_pnl():
    """If this drifts, the sweep is no longer measuring the same trades.

    The engine wrote gross_pnl and the two fees it actually charged;
    re-costing at taker must land on exactly that net, which is what
    makes the maker comparison an apples-to-apples one.
    """
    taker_rate = fee_rate("BTCUSD", "taker")
    maker_rate = fee_rate("BTCUSD", "maker")
    entry, exit_, qty, gross = 80_000.0, 81_000.0, 0.003, 3.0
    trade = _trade(gross=gross, entry=entry, exit_=exit_, qty=qty)
    trade["entry_fee"] = entry * qty * taker_rate
    trade["exit_fee"] = exit_ * qty * taker_rate

    row = trade_economics(trade)
    assert abs(row["taker_entry_fee"] - trade["entry_fee"]) < 1e-9
    assert abs(row["exit_fee"] - trade["exit_fee"]) < 1e-9
    assert abs(
        row["taker_case_pnl"]
        - (gross - trade["entry_fee"] - trade["exit_fee"])
    ) < 1e-9


# ---------------------------------------------------------------
# TAKE_IF_CROSSED: the policy the doc actually specifies
# ---------------------------------------------------------------


def test_take_if_crossed_at_zero_fill_equals_always_taker():
    econ = economics([_trade(2.0), _trade(-1.0), _trade(3.0)])
    assert abs(
        expected_pnl(econ, 0.0, TAKE_IF_CROSSED) - econ["taker_expectancy"]
    ) < 1e-12


def test_take_if_crossed_at_full_fill_equals_maker_case():
    econ = economics([_trade(2.0), _trade(-1.0)])
    assert abs(
        expected_pnl(econ, 1.0, TAKE_IF_CROSSED)
        - econ["maker_case_expectancy"]
    ) < 1e-12


def test_take_if_crossed_is_never_worse_than_taking():
    """A crossed level cancels the rest and takes, so there is no
    missed-opportunity cost - the fee discount can only help."""
    econ = economics([_trade(-5.0), _trade(4.0), _trade(-1.0), _trade(2.0)])
    for p in FILL_RATE_GRID:
        assert expected_pnl(econ, p, TAKE_IF_CROSSED) >= (
            econ["taker_expectancy"] - 1e-12
        )


def test_take_if_crossed_rises_monotonically_with_fill_rate():
    econ = economics([_trade(3.0), _trade(-2.0), _trade(1.0)])
    values = [expected_pnl(econ, p, TAKE_IF_CROSSED) for p in FILL_RATE_GRID]
    assert values == sorted(values)


# ---------------------------------------------------------------
# MAKER_ONLY: the pessimistic bound
# ---------------------------------------------------------------


def test_maker_only_at_zero_fill_earns_nothing():
    econ = economics([_trade(5.0), _trade(-1.0)])
    assert abs(expected_pnl(econ, 0.0, MAKER_ONLY)) < 1e-12


def test_maker_only_at_full_fill_equals_maker_case():
    econ = economics([_trade(5.0), _trade(-1.0)])
    assert abs(
        expected_pnl(econ, 1.0, MAKER_ONLY) - econ["maker_case_expectancy"]
    ) < 1e-12


def test_maker_only_can_be_worse_than_taking():
    """The whole point of reporting both policies: missing a winner is
    not free, so a thin fill rate LOSES versus just taking."""
    trades = [_trade(10.0)] + [_trade(-1.0)] * 5
    econ = economics(trades)
    low_fill = expected_pnl(econ, 0.2, MAKER_ONLY)
    assert low_fill < econ["taker_expectancy"]


# ---------------------------------------------------------------
# Threshold reporting
# ---------------------------------------------------------------


def test_parity_is_none_when_taker_is_already_ahead():
    # A maker case WORSE than taker cannot be reached by any fill rate.
    trades = [_trade(-5.0), _trade(-4.0)]
    econ = economics(trades)
    assert econ["maker_case_net"] <= 0
    assert parity_fill_rate(econ) is None


def test_parity_rate_is_the_ratio_that_matches_taking():
    trades = [_trade(10.0), _trade(-1.0), _trade(8.0), _trade(-2.0)]
    econ = economics(trades)
    parity = parity_fill_rate(econ)
    assert 0.0 < parity < 1.0
    # At parity the maker-only path equals always-taker.
    maker_only = expected_pnl(econ, parity, MAKER_ONLY)
    assert abs(maker_only - econ["taker_expectancy"]) < 1e-9


def test_profit_rate_is_none_when_a_maker_fill_is_not_profitable():
    econ = economics([_trade(-5.0), _trade(-4.0)])
    assert econ["maker_case_expectancy"] < 0
    assert profit_fill_rate(econ) is None


def test_profit_rate_is_zero_when_the_maker_case_already_earns():
    econ = economics([_trade(5.0), _trade(-1.0)])
    assert econ["maker_case_expectancy"] > 0
    assert profit_fill_rate(econ) == 0.0


# ---------------------------------------------------------------
# Robustness
# ---------------------------------------------------------------


def test_empty_trade_list_is_safe():
    econ = economics([])
    assert econ["trades"] == 0
    assert expected_pnl(econ, 0.5, TAKE_IF_CROSSED) == 0.0
    assert sweep([])["economics"]["trades"] == 0


def test_unknown_policy_raises_rather_than_silently_defaulting():
    econ = economics([_trade(1.0)])
    try:
        expected_pnl(econ, 0.5, "not_a_policy")
    except ValueError:
        return
    raise AssertionError("an unknown policy must not silently compute")


def test_sweep_grid_is_monotone_under_the_default_policy():
    trades = [_trade(4.0), _trade(-3.0), _trade(2.0), _trade(-1.0)]
    result = sweep(trades)
    nets = [row["net"] for row in result["grid"]]
    assert nets == sorted(nets)