"""The $2 affordability ladder (learning/affordability.py).

Pinned here because the first implementation had a real bug worth
never repeating: the ladder took the cheapest symbol across ALL of
them and then dropped that rung if it was already fundable. XRP is
fundable at $0.35, so at $2 the ladder printed "every roster symbol is
already fundable" and showed NO milestones -- hiding the BTCUSD rung,
which is the actual next thing worth trading toward. A ladder that
reports "nothing to do" when three symbols are blocked is worse than
no ladder, because it reads as reassurance.
"""

import pytest

from learning import affordability as A


@pytest.fixture(autouse=True)
def _stable_prices(monkeypatch):
    """Deterministic prices: the archive moves under the test otherwise."""
    prices = {
        "BTCUSD": 85000.0,
        "ETHUSD": 2700.0,
        "SOLUSD": 120.0,
        "DOGEUSD": 0.093,
        "XRPUSD": 1.50,
        "PAXGUSD": 4150.0,
    }
    monkeypatch.setattr(A, "_last_close", lambda symbol: prices.get(symbol))


def test_one_lot_notional_uses_lot_size_times_price():
    rows = A.symbol_requirements(["XRPUSD", "BTCUSD"])
    by_symbol = {r["symbol"]: r for r in rows}
    assert by_symbol["XRPUSD"]["one_lot_notional"] == pytest.approx(1.50, abs=0.01)
    assert by_symbol["BTCUSD"]["one_lot_notional"] == pytest.approx(85.0, abs=0.01)


def test_min_balance_matches_the_risk_engines_own_arithmetic():
    """Cross-check against risk.calculate_position_size, so this report
    cannot drift from the thing that actually refuses the order."""
    from config.instruments import get_spec
    from risk.risk_engine import RiskViolation, calculate_position_size

    symbol, price = "BTCUSD", 85000.0
    row = next(
        r for r in A.symbol_requirements([symbol])
        if r["symbol"] == symbol
    )
    floor = row["ladder"]["taker fee-wall floor"]
    needed = floor["min_balance_for_one_lot"]
    stop = price * (1.0 - floor["stop_fraction"])

    # At the reported balance it must succeed...
    result = calculate_position_size(
        needed + 0.01, 0.02, price, stop, symbol=symbol
    )
    assert result["lots"] >= 1
    # ...and just below it must be refused.
    with pytest.raises(RiskViolation):
        calculate_position_size(needed - 0.05, 0.02, price, stop, symbol=symbol)


class TestLadderShowsTheNextMilestone:
    def test_blocked_symbols_appear_even_when_a_cheaper_one_is_funded(self):
        result = A.affordability(
            ["XRPUSD", "BTCUSD", "ETHUSD"], balance=2.0
        )
        assert "XRPUSD" in result["fundable"]
        assert "BTCUSD" in result["blocked"]
        assert result["ladder"], (
            "a blocked symbol existed but the ladder was empty -- this is "
            "the regression: it made a partially-blocked account read as "
            "fully unblocked"
        )
        needed = [r["balance_needed"] for r in result["ladder"]]
        assert all(n > 2.0 for n in needed), (
            "the ladder must only carry milestones ABOVE this balance"
        )
        assert min(needed) > 2.0

    def test_ladder_is_sorted_by_balance(self):
        result = A.affordability(
            ["BTCUSD", "ETHUSD", "XRPUSD", "SOLUSD"], balance=2.0
        )
        needed = [r["balance_needed"] for r in result["ladder"]]
        assert needed == sorted(needed)

    def test_a_fully_funded_account_has_no_rungs(self):
        result = A.affordability(["XRPUSD"], balance=1000.0)
        assert result["fundable"] == ["XRPUSD"]
        assert result["ladder"] == []


class TestVerdict:
    def test_nothing_fundable_names_the_first_milestone(self):
        result = A.affordability(["BTCUSD"], balance=0.05)
        text = A.verdict(result)
        assert "No roster symbol is fundable" in text
        assert "Next milestone" in text

    def test_partial_fundability_lists_both_sides(self):
        result = A.affordability(["XRPUSD", "BTCUSD"], balance=2.0)
        text = A.verdict(result)
        assert "Fundable" in text
        assert "XRPUSD" in text
        assert "Blocked" in text
        assert "BTCUSD" in text


def test_fee_toll_is_reported_per_stop_width():
    """The toll is what decides whether a strategy can pay for itself,
    so it must be present and must FALL as the stop widens."""
    result = A.affordability(["XRPUSD"], balance=2.0)
    ladder = result["rows"][0]["ladder"]
    tolls = [
        ladder[label]["fee_to_risk_R"]
        for label in ladder
        if ladder[label].get("fee_to_risk_R")
    ]
    assert tolls, "no fee-to-risk toll reported"
    wide = ladder["wide 1.00%"]["fee_to_risk_R"]
    floor = ladder["taker fee-wall floor"]["fee_to_risk_R"]
    assert wide < floor, (
        f"a wider stop must cost less in fees ({wide}R vs {floor}R) -- the "
        "whole basis of the wide-stop preference"
    )
