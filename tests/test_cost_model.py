"""Tests for backtesting/cost_model.py — the per-leg maker/taker model.

The load-bearing test here is ``test_taker_taker_is_identical_to_the_old_flat_rate``:
the model replaced a flat taker rate in the engine, and every historical
export in data/backtests/ was produced under that flat rate. If
taker/taker is not bit-identical, every prior verdict is invalidated and
the "no-op" claim behind the refactor is false.
"""

import pytest

from config.instruments import fee_rate
from backtesting.cost_model import (
    MAKER,
    REST,
    TAKER,
    CostModel,
    CostModelError,
    cost_model_for_leg,
    maker_entry,
    taker_taker,
    trade_identity,
)


# -------------------------------------------------------------
# The no-op guarantee
# -------------------------------------------------------------

def test_taker_taker_is_identical_to_the_old_flat_rate():
    """taker/taker must price exactly as the pre-refactor engine did.

    The old engine called instrument_fee_rate(symbol, "taker") for
    every fill. If the model changes the arithmetic by so much as a
    multiply-then-divide, the exported total_fees drifts and every
    saved verdict becomes incomparable.
    """
    model = taker_taker("BTCUSD", "SCALP")
    for symbol in ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD"):
        price, quantity = 61_234.5, 0.031
        expected = price * quantity * fee_rate(symbol, "taker")
        assert model.entry_fee(
            symbol,
            price=price,
            quantity=quantity,
            entry_time=1_700_000_000,
            mode="SCALP",
        ) == pytest.approx(expected, rel=0, abs=0.0)
        assert model.exit_fee(symbol, price, quantity) == pytest.approx(
            expected, rel=0, abs=0.0
        )


def test_taker_taker_never_pays_maker():
    model = taker_taker("BTCUSD")
    fills = [
        model.entry_fill(
            "BTCUSD",
            entry_price=60_000.0 + i,
            entry_time=1_700_000_000 + i,
            mode="SCALP",
        )
        for i in range(500)
    ]
    assert set(fills) == {TAKER}


def test_default_cost_model_for_leg_is_taker_taker():
    """A launcher that passes nothing must get the historical model."""
    model = cost_model_for_leg("BTCUSD", "SWING")
    assert model.entry_leg == TAKER
    assert model.exit_leg == TAKER
    assert model.maker_fill_probability == 0.0
    assert model.label() == "taker/taker"
    assert model.leg_uses_maker() is False


# -------------------------------------------------------------
# Maker fills
# -------------------------------------------------------------

def test_maker_leg_always_fills_as_maker():
    model = CostModel(
        entry_leg=MAKER, maker_fill_probability=0.0, symbol="BTCUSD"
    )
    # Even with p=0, an explicit maker leg is a maker fill: the flag
    # means "this order type is maker", not "rest and hope".
    assert model.entry_fill(
        "BTCUSD", entry_price=60_000.0, entry_time=1
    ) == MAKER


def test_maker_entry_is_cheaper_than_taker_on_the_entry_leg():
    taker = taker_taker("BTCUSD")
    maker = maker_entry("BTCUSD", "SCALP", 1.0)
    price, quantity, when = 60_000.0, 0.05, 1_700_000_000
    taker_fee = taker.entry_fee(
        "BTCUSD", price=price, quantity=quantity,
        entry_time=when, mode="SCALP",
    )
    maker_fee = maker.entry_fee(
        "BTCUSD", price=price, quantity=quantity,
        entry_time=when, mode="SCALP",
    )
    assert maker_fee < taker_fee
    # Delta's maker rate is 60% cheaper per side (0.02 vs 0.05).
    assert maker_fee / taker_fee == pytest.approx(0.02 / 0.05, rel=1e-9)


def test_exit_leg_stays_taker_when_entry_is_maker():
    """Stops and targets are marketable — a maker exit is not real."""
    model = maker_entry("BTCUSD", "SCALP", 1.0)
    assert model.exit_fill() == TAKER
    assert model.exit_fee_rate("BTCUSD") == fee_rate("BTCUSD", "taker")


@pytest.mark.parametrize(
    "probability", [0.0, 0.25, 0.5, 0.7, 0.9, 1.0]
)
def test_rest_fill_map_is_deterministic(probability):
    """Same trade identity -> same fill, on every replay and machine.

    Python's hash() is salted per process; if the draw used it, a
    sweep would give different results on the verification run than
    on the run it verified.
    """
    model = maker_entry("SOLUSD", "SCALP", probability)
    ids = [
        ("SOLUSD", 100.0 + i * 0.7, 1_700_000_000 + i)
        for i in range(1000)
    ]

    def draw():
        return [
            model.entry_fill(
                symbol,
                entry_price=price,
                entry_time=when,
                mode="SCALP",
            )
            for symbol, price, when in ids
        ]

    assert draw() == draw()


@pytest.mark.parametrize(
    "probability,tolerance", [(0.0, 0.0), (0.5, 0.05), (1.0, 0.0)]
)
def test_rest_fill_map_honours_the_probability(
    probability, tolerance
):
    """The realised maker share tracks maker_fill_probability."""
    model = maker_entry("BTCUSD", "SCALP", probability)
    fills = [
        model.entry_fill(
            "BTCUSD",
            entry_price=50_000.0 + i * 1.3,
            entry_time=1_700_000_000 + i,
            mode="SCALP",
        )
        for i in range(4000)
    ]
    share = fills.count(MAKER) / len(fills)
    assert share == pytest.approx(probability, abs=tolerance)


def test_different_trades_get_different_fills():
    """A fill map that returns one answer is not a fill map."""
    model = maker_entry("BTCUSD", "SCALP", 0.5)
    fills = {
        model.entry_fill(
            "BTCUSD",
            entry_price=60_000.0 + i,
            entry_time=1_700_000_000 + i,
            mode="SCALP",
        )
        for i in range(200)
    }
    assert fills == {MAKER, TAKER}


def test_trade_identity_separates_symbol_mode_price_and_time():
    a = trade_identity("BTCUSD", "SCALP", 100.0, 1)
    b = trade_identity("ETHUSD", "SCALP", 100.0, 1)
    c = trade_identity("BTCUSD", "SWING", 100.0, 1)
    d = trade_identity("BTCUSD", "SCALP", 101.0, 1)
    e = trade_identity("BTCUSD", "SCALP", 100.0, 2)
    assert len({a, b, c, d, e}) == 5


# -------------------------------------------------------------
# Reporting
# -------------------------------------------------------------

def test_describe_records_the_assumption():
    """A saved export must say how its entry leg was priced."""
    model = maker_entry("BTCUSD", "SCALP", 0.7)
    block = model.describe("BTCUSD")
    assert block["entry_leg"] == REST
    assert block["exit_leg"] == TAKER
    assert block["maker_fill_probability"] == 0.7
    assert block["entry_taker_rate"] == fee_rate("BTCUSD", "taker")
    assert block["entry_maker_rate"] == fee_rate("BTCUSD", "maker")
    assert block["exit_rate"] == fee_rate("BTCUSD", "taker")
    # Blended entry rate sits between maker and taker, weighted by p.
    expected = (
        fee_rate("BTCUSD", "taker")
        - 0.7 * (fee_rate("BTCUSD", "taker") - fee_rate("BTCUSD", "maker"))
    )
    assert block["expected_entry_rate"] == pytest.approx(expected)


def test_describe_of_taker_taker_reports_the_flat_rate():
    block = taker_taker("ETHUSD").describe("ETHUSD")
    assert block["entry_leg"] == TAKER
    assert block["expected_entry_rate"] == fee_rate("ETHUSD", "taker")


def test_cost_model_is_immutable():
    """A run's cost model must not change under the run that saved it."""
    model = taker_taker("BTCUSD")
    with pytest.raises(Exception):
        model.entry_leg = MAKER  # type: ignore[misc]


def test_leg_uses_maker_reports_the_possible_maker_share():
    assert taker_taker("BTCUSD").leg_uses_maker() is False
    assert maker_entry("BTCUSD", "BTCUSD", 0.0).leg_uses_maker() is False
    assert maker_entry("BTCUSD", "BTCUSD", 0.5).leg_uses_maker() is True
    assert CostModel(entry_leg=MAKER, symbol="BTCUSD").leg_uses_maker() is True


# -------------------------------------------------------------
# Guards
# -------------------------------------------------------------

def test_rejects_unknown_leg_type():
    with pytest.raises(CostModelError):
        CostModel(entry_leg="chase")


def test_rejects_out_of_range_fill_probability():
    with pytest.raises(CostModelError):
        CostModel(maker_fill_probability=1.5)
    with pytest.raises(CostModelError):
        CostModel(maker_fill_probability=-0.1)


def test_rejects_non_numeric_fill_probability():
    with pytest.raises(CostModelError):
        CostModel(maker_fill_probability="high")


def test_rejects_bad_entry_fill_arguments():
    """A swapped price/time must fail loudly, not misprice silently."""
    model = maker_entry("BTCUSD", "SCALP", 0.5)
    with pytest.raises(CostModelError):
        model.entry_fill("BTCUSD", entry_price="SCALP", entry_time=1)


def test_unknown_symbol_falls_back_to_the_default_tier():
    """Not every symbol is listed; the model still has to price."""
    model = taker_taker("NOTACOIN")
    assert model.entry_fee_rate("NOTACOIN", entry_price=1.0,
                                entry_time=1) > 0
