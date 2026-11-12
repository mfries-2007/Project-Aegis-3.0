"""The shared-equity replay settles cash on the EXIT, and must keep doing so.

Until 2026-11-12 `simulate()` iterated in entry order and added each trade's net
to equity at its ENTRY, so a trade opened at 09:00 and closed at 17:00 was
banked before a trade opened at 10:00 was sized. Measured on the three live
books, 202 of 655 entries were sized from equity containing an unclosed trade.
These tests pin the ordering on a trade set small enough to do by hand, so the
section 17 headline cannot silently go back to the lookahead numbers.
"""

import random

import pytest

from tools.portfolio_replay import simulate

DETAIL = "tiny synthetic set, $30 start, 5% risk"


def _trade(entry_time, exit_time, entry, exit_, side="BUY", symbol="TEST"):
    """One replay row. risk_per_unit is what 5% risk is divided by."""
    return {
        "symbol": symbol,
        "side": side,
        "entry_time": entry_time,
        "exit_time": exit_time,
        "entry": entry,
        "exit": exit_,
        "risk_per_unit": abs(exit_ - entry) or 1.0,
    }


def _run(trades, balance=30.0):
    return simulate(
        trades,
        balance=balance,
        risk_pct=0.05,
        leverage=100.0,
        lot_of=lambda symbol: 0.1,
        leg_fee=lambda symbol, kind="maker": 0.0,
        fill_prob=1.0,
        miss_mode="skip",
        rng=random.Random(0),
    )


def test_cash_moves_on_the_exit_not_the_entry():
    """B sizes from $30, not from A's unclosed loss.

    A: BUY 1.00 -> 0.50, open at t=0, closes at t=100. 5% of $30 is $1.50 of
       risk against $0.50/unit, so 3.0 units and a -$1.50 loss.
    B: BUY 1.00 -> 2.00, opens at t=10 -- while A is still open -- closes at
       t=20. Risk is $1.00/unit, so $1.50 sizes 1.5 units, one lot of 0.1
       either way: 1.5 units on exit-order settlement.

    Sizing B at its entry from equity that had already banked A would use
    $28.50 and take 14 lots = 1.4 units instead of 15 lots = 1.5.
    """
    a = _trade(0, 100, 1.0, 0.5)
    b = _trade(10, 20, 1.0, 2.0)

    closed, equity, max_dd, unsized, missed = _run([a, b])

    by_exit = [r["exit_time"] for r in closed]
    assert by_exit == [20, 100], f"closed in exit order, got {by_exit}"
    assert closed[0]["units"] == pytest.approx(1.5), (
        "B was sized from equity containing A's unclosed loss "
        f"({closed[0]['units']} units, expected 1.5) -- {DETAIL}"
    )
    assert closed[0]["net"] == pytest.approx(1.5)
    assert closed[1]["units"] == pytest.approx(3.0)
    assert closed[1]["net"] == pytest.approx(-1.5)

    # Equity only ever moves at an exit, and A's loss is applied last.
    assert [round(r["equity"], 6) for r in closed] == [31.5, 30.0]
    assert equity == pytest.approx(30.0)
    assert unsized == 0 and missed == 0
    # peak $31.50 at B's exit, trough $30.00 at A's: 1.5 / 31.5.
    assert max_dd == pytest.approx(1.5 / 31.5)


def test_every_entry_is_sized_only_from_trades_already_closed():
    """Property over staggered trades: prior EXITS only, never an open trade."""
    rng = random.Random(7)
    trades = []
    for i in range(6):
        entry_time = i * 10
        exit_time = entry_time + 15 + i * 5      # every trade overlaps the next
        entry = 1.0 + i * 0.1
        hold = rng.choice([-1, 1])
        trades.append(_trade(entry_time, exit_time, entry, entry + hold * 0.5))

    closed, equity, *_ = _run(trades)

    def units_for(equity_at_open, row):
        units = (equity_at_open * 0.05) / row["risk_per_unit"]
        units = min(units, (equity_at_open * 100.0) / row["entry"])
        return int(units / 0.1) * 0.1

    for row in closed:
        # Equity this entry could see: the start, plus every trade that had
        # already CLOSED before it opened. Never its own net, never a trade
        # that is still open. An exit stamped at the same second as an entry
        # happens after it (events sort entry-first), so it is not yet cash.
        visible = 30.0 + sum(
            other["net"] for other in closed
            if other["exit_time"] < row["entry_time"]
        )
        assert row["units"] == pytest.approx(units_for(visible, row)), (
            f"trade opening {row['entry_time']} was sized from the wrong cash "
            f"({row['units']} units, expected {units_for(visible, row)}) -- {DETAIL}"
        )

    assert equity == pytest.approx(30.0 + sum(r["net"] for r in closed))
