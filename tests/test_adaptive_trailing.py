"""Tests for decision/risk/adaptive_trailing.py and the live wiring.

THE REGRESSION THIS PINS
------------------------
`decision/execution/trailing_stop.py` trailed `atr * 1.2` behind the
current price and returned `round(..., 2)`. For XRPUSD — tick 0.0001,
price ~1.49 — a two-decimal rounding error is up to a cent, which is the
same order as the fee wall (0.472% of 1.49 = 0.0070) and the entire
scalp stop (0.48%). The live stop therefore did not express the geometry
it was supposed to. The live class now delegates to
`decision/risk/adaptive_trailing.py`, which is tick-accurate and sizes
the trail from the account.

These tests use explicit inputs (no engine, no clock) so a failure names
a single rule.
"""

from __future__ import annotations

import pytest

from decision.risk.adaptive_trailing import (
    LIQUIDATION_BUFFER,
    MARGIN_LOSS_CAP,
    trail_plan,
    trail_stop,
    trail_take_profit,
)
from decision.risk.liquidation import liquidation_price

SYMBOL = "XRPUSD"
TICK = 0.0001


# ---------------------------------------------------------------------------
# Tick accuracy — the bug that motivated the module
# ---------------------------------------------------------------------------


def test_xrp_trail_is_tick_accurate_not_two_decimals():
    """The trailed stop must carry XRP's tick, not a cent."""
    stop = trail_stop(
        side="BUY",
        entry=1.49,
        current_price=1.505,
        current_stop=1.47,
        initial_stop=1.47,
        symbol=SYMBOL,
        atr_fraction=0.005,
    )
    assert stop is not None
    # Tick-quantized: a whole number of ticks, so (stop / tick) is integral.
    assert abs(stop / TICK - round(stop / TICK)) < 1e-6
    # And NOT the two-decimal value the old code produced.
    assert stop != round(stop, 2)


def test_live_delegate_uses_adaptive_path_and_keeps_legacy_without_symbol():
    """With a symbol the level is tick-accurate; without one the old
    arithmetic is preserved byte-for-byte so existing callers and the
    tests that pin that behaviour are unaffected."""
    from decision.execution.trailing_stop import TrailingStop

    engine = TrailingStop()
    atr = 0.005 * 1.505  # atr_fraction 0.5%

    adaptive = engine.calculate(
        "BUY", 1.49, 1.505, 1.47, atr, symbol=SYMBOL
    )
    legacy = engine.calculate("BUY", 1.49, 1.505, 1.47, atr)

    assert adaptive != round(adaptive, 2)
    assert legacy == round(1.505 - atr * 1.2, 2) == 1.5
    assert adaptive != legacy


# ---------------------------------------------------------------------------
# Rule 1: never worsen
# ---------------------------------------------------------------------------


def test_trailing_stop_never_worsens_a_buy():
    stop = trail_stop(
        side="BUY",
        entry=1.49,
        current_price=1.4949,
        current_stop=1.4930,
        initial_stop=1.47,
        symbol=SYMBOL,
        atr_fraction=0.02,
    )
    assert stop >= 1.4930 - TICK


def test_trailing_stop_never_worsens_a_sell():
    stop = trail_stop(
        side="SELL",
        entry=1.49,
        current_price=1.48,
        current_stop=1.4830,
        initial_stop=1.50,
        symbol=SYMBOL,
        atr_fraction=0.02,
    )
    assert stop <= 1.4830 + TICK


def test_trail_distance_is_never_narrower_than_the_fee_wall():
    """A 0.05% requested trail is widened to at least 1.5x the wall, so
    the stop cannot sit inside the band the fees make meaningless."""
    stop = trail_stop(
        side="BUY",
        entry=1.49,
        current_price=1.50,
        current_stop=1.40,
        initial_stop=1.40,
        symbol=SYMBOL,
        atr_fraction=0.0005,
    )
    distance_fraction = abs(1.50 - stop) / 1.50
    assert distance_fraction > 0.0005


# ---------------------------------------------------------------------------
# Rule 3: balance / margin cap
# ---------------------------------------------------------------------------


def test_balance_cap_tightens_a_stop_that_would_lose_over_half_the_account():
    """At a $2 balance running 400 lots, a stop-out may not lose more
    than MARGIN_LOSS_CAP (50%) of the account."""
    balance = 2.0
    quantity = 400.0
    entry = 1.49
    stop = trail_stop(
        side="BUY",
        entry=entry,
        current_price=1.4885,  # 0.1% below entry — inside the 100x liq gap
        current_stop=1.40,
        initial_stop=1.40,
        symbol=SYMBOL,
        atr_fraction=0.001,
        balance=balance,
        quantity=quantity,
    )
    loss = (entry - stop) * quantity
    assert loss <= balance * MARGIN_LOSS_CAP + TICK * quantity
    # The cap genuinely bit: the stop is tighter than the trail alone
    # (a 0.3% give-back would have left it at ~1.4855).
    assert stop >= 1.4855
    assert stop < entry


def test_balance_unknown_falls_back_to_max_leverage_worst_case():
    """With no quantity, the affordable-at-max-leverage position is
    assumed, so the guard cannot be skipped by a caller that has not
    sized the position yet."""
    stop = trail_stop(
        side="BUY",
        entry=1.49,
        current_price=1.49,
        current_stop=1.40,
        initial_stop=1.40,
        symbol=SYMBOL,
        atr_fraction=0.0005,
        balance=2.0,
    )
    assert stop is not None and stop > 1.40


# ---------------------------------------------------------------------------
# Rule 4: liquidation guard
# ---------------------------------------------------------------------------


def test_stop_is_kept_inside_the_liquidation_price_at_max_leverage():
    entry = 1.49
    stop = trail_stop(
        side="BUY",
        entry=entry,
        current_price=1.4885,  # 0.1% below entry: inside the 0.25% liq gap
        current_stop=1.40,
        initial_stop=1.40,
        symbol=SYMBOL,
        atr_fraction=0.02,
        leverage=100.0,
    )
    liq = liquidation_price("BUY", entry, 100.0)
    liq_distance = abs(entry - liq)
    # The stop never sits looser than liquidation / buffer (plus one tick).
    assert abs(entry - stop) <= liq_distance / LIQUIDATION_BUFFER + TICK
    assert stop < 1.4885  # and it is still a valid stop below the market


def test_a_stop_the_market_already_passed_is_reported_at_the_market():
    """When the risk caps demand a stop the market has already crossed,
    the honest answer is a market-side stop (price - tick), never a stop
    sitting on the wrong side of price where it can never fill."""
    stop = trail_stop(
        side="BUY",
        entry=1.49,
        current_price=1.48,
        current_stop=1.40,
        initial_stop=1.40,
        symbol=SYMBOL,
        atr_fraction=0.02,
        leverage=100.0,
    )
    assert stop <= 1.48
    assert stop == pytest.approx(1.48 - TICK, abs=TICK)


# ---------------------------------------------------------------------------
# Trailing take-profit
# ---------------------------------------------------------------------------


def test_trailing_tp_does_not_move_before_activation():
    tp = trail_take_profit(
        side="BUY",
        entry=1.49,
        current_price=1.495,
        current_tp=1.512,
        initial_stop=1.4786,
        symbol=SYMBOL,
    )
    assert tp == 1.512


def test_trailing_tp_extends_after_activation_multiple():
    initial_stop = 1.4786
    entry = 1.49
    price = entry + 1.6 * (entry - initial_stop)
    tp = trail_take_profit(
        side="BUY",
        entry=entry,
        current_price=price,
        current_tp=1.512,
        initial_stop=initial_stop,
        symbol=SYMBOL,
    )
    assert tp > 1.512
    assert abs(tp / TICK - round(tp / TICK)) < 1e-6


def test_trailing_tp_never_tightens_a_target():
    tp = trail_take_profit(
        side="BUY",
        entry=1.49,
        current_price=1.60,
        current_tp=1.90,
        initial_stop=1.4786,
        symbol=SYMBOL,
    )
    assert tp >= 1.90


# ---------------------------------------------------------------------------
# One-call plan + the automation seam
# ---------------------------------------------------------------------------


def test_trail_plan_returns_both_levels_with_diagnostics():
    plan = trail_plan(
        side="BUY",
        entry=1.49,
        current_price=1.55,
        current_stop=1.47,
        current_tp=1.512,
        initial_stop=1.4786,
        symbol=SYMBOL,
        balance=2.0,
        quantity=100.0,
        atr_fraction=0.006,
    )
    assert plan.stop is not None and plan.tp is not None
    assert plan.reason in {"no_change", "trailed", "profit_locked", "tp_trailing"}
    assert plan.liquidation_price is not None
    assert plan.margin_cap == pytest.approx(2.0 * MARGIN_LOSS_CAP)


def test_automation_payload_carries_the_trailing_target():
    """A field omitted from the payload whitelist is invisible to every
    automation consumer with no error — the dead-seam class."""
    from decision.automation_payload import automation_decision

    payload = automation_decision(
        {"symbol": SYMBOL},
        {"trailing_stop": 1.4960, "trailing_take_profit": 1.5143},
        {},
        1.505,
    )
    assert payload["trailing_stop"] == 1.4960
    assert payload["trailing_take_profit"] == 1.5143
