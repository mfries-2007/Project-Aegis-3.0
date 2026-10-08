"""
Acceptance tests for `execution/borrow_cost.py` (item [2] of
docs/IMPLEMENTATION_PLAN_2026_10_04.md).

The criteria come from that plan and are restated here as executable
assertions, because a plan's acceptance section that nothing checks is a
comment, not a contract.
"""

import pytest

from execution.borrow_cost import (
    SECONDS_PER_YEAR, borrow_cost, borrow_horizon, borrow_rate_is_known,
    fetch_annualized_borrow,
)


class TestScaling:
    """Cost scales linearly in notional and linearly in hold."""

    def test_linear_in_notional(self):
        one = borrow_cost(1000.0, 8 * 3600.0, 10.95, symbol="BTCUSD")
        two = borrow_cost(2000.0, 8 * 3600.0, 10.95, symbol="BTCUSD")
        assert one["borrow_cost_usd"] > 0
        assert two["borrow_cost_usd"] == pytest.approx(
            2.0 * one["borrow_cost_usd"], rel=1e-12
        )

    def test_linear_in_hold_duration(self):
        one = borrow_cost(1000.0, 3600.0, 10.95, symbol="BTCUSD")
        six = borrow_cost(1000.0, 6 * 3600.0, 10.95, symbol="BTCUSD")
        assert six["borrow_cost_usd"] == pytest.approx(
            6.0 * one["borrow_cost_usd"], rel=1e-12
        )

    def test_annualised_rate_scales_the_cost(self):
        cheap = borrow_cost(1000.0, 3600.0, 10.0)
        dear = borrow_cost(1000.0, 3600.0, 20.0)
        assert dear["borrow_cost_usd"] == pytest.approx(
            2.0 * cheap["borrow_cost_usd"], rel=1e-12
        )

    def test_matches_hand_computed_value(self):
        # 1000 USD notional, 10.95%/yr, half a year -> 54.75 USD exactly.
        out = borrow_cost(1000.0, SECONDS_PER_YEAR / 2.0, 10.95)
        assert out["borrow_cost_usd"] == pytest.approx(54.75, rel=1e-12)


class TestUnknownIsNotZero:
    """The plan's second acceptance criterion, and the one that matters."""

    def test_missing_rate_returns_none_not_zero(self):
        out = borrow_cost(1000.0, 3600.0, None, symbol="XRPUSD")
        assert out["borrow_cost_usd"] is None, (
            "an unmeasured borrow rate must read as UNKNOWN, not 0.0 — "
            "0.0 would say 'borrowing was free', which is the most "
            "expensive wrong answer available here"
        )
        assert out["reason"] == "borrow_rate_unknown"

    def test_measured_zero_rate_is_distinct_from_unknown(self):
        out = borrow_cost(1000.0, 3600.0, 0.0, symbol="FREECOIN")
        assert out["borrow_cost_usd"] == 0.0
        assert out["reason"] is None, (
            "a genuinely free borrow rate is a real measured answer and "
            "must not be reported as unknown"
        )
        assert borrow_rate_is_known(0.0) is True
        assert borrow_rate_is_known(None) is False

    def test_junk_rate_is_unknown(self):
        assert borrow_rate_is_known("") is False
        assert borrow_rate_is_known("abc") is False
        assert borrow_cost(1000.0, 3600.0, "abc")["reason"] == (
            "borrow_rate_unknown"
        )

    def test_rate_source_is_recorded(self):
        out = borrow_cost(1000.0, 3600.0, 10.95, rate_source="exchange")
        assert out["rate_source"] == "exchange"
        default = borrow_cost(1000.0, 3600.0, 10.95)
        assert default["rate_source"] == "exchange"


class TestInputValidation:
    def test_negative_hold_rejected(self):
        assert borrow_cost(1000.0, -60.0, 10.95)["reason"] == (
            "negative_hold"
        )

    def test_zero_hold_is_a_real_zero_not_unknown(self):
        out = borrow_cost(1000.0, 0.0, 10.95)
        assert out["borrow_cost_usd"] == 0.0
        assert out["reason"] is None

    def test_nan_rejected(self):
        assert borrow_cost(float("nan"), 60.0, 10.95)["reason"] == "nan_input"

    def test_junk_notional_rejected(self):
        assert borrow_cost("abc", 60.0, 10.95)["reason"] == (
            "bad_notional_or_hold"
        )

    def test_negative_notional_uses_absolute_value(self):
        # A short's exposure is signed by side; the COST is on the
        # magnitude, so sign must not flip the charge.
        positive = borrow_cost(1000.0, 3600.0, 10.95)
        negative = borrow_cost(-1000.0, 3600.0, 10.95)
        assert positive["borrow_cost_usd"] == pytest.approx(
            negative["borrow_cost_usd"]
        )


class TestHorizon:
    def test_horizon_inverts_cost(self):
        notional, rate, target = 1000.0, 10.95, 5.0
        seconds = borrow_horizon(notional, rate, target)
        assert seconds is not None
        out = borrow_cost(notional, seconds, rate)
        assert out["borrow_cost_usd"] == pytest.approx(target, rel=1e-9)

    def test_unknown_rate_gives_no_horizon(self):
        assert borrow_horizon(1000.0, None, 5.0) is None

    def test_zero_rate_gives_no_finite_horizon(self):
        # Borrow-free means the horizon is infinite, and None is how this
        # module says "there is no answer", not "the answer is 0 seconds".
        assert borrow_horizon(1000.0, 0.0, 5.0) is None


class TestFetch:
    """A fake market, so no network and no credentials are needed."""

    class _Market:
        def __init__(self, rows):
            self._rows = rows

        def products(self):
            return {"success": True, "result": self._rows}

    def test_reads_perpetual_borrow_rates(self):
        market = self._Market([
            {"symbol": "BTCUSD", "contract_type": "perpetual_futures",
             "annualized_borrow_rate": "10.95"},
            {"symbol": "ETHUSD", "contract_type": "perpetual_futures",
             "annualized_borrow_rate": 12.5},
        ])
        rates = fetch_annualized_borrow(market)
        assert rates["BTCUSD"] == pytest.approx(10.95)
        assert rates["ETHUSD"] == pytest.approx(12.5)

    def test_spot_rows_are_excluded(self):
        # A spot row with 0.0 must not become "borrowing is free".
        market = self._Market([
            {"symbol": "BTC_INR", "contract_type": "spot",
             "annualized_borrow_rate": 0.0},
        ])
        assert fetch_annualized_borrow(market) == {}

    def test_symbol_without_a_rate_is_absent_not_zero(self):
        market = self._Market([
            {"symbol": "XRPUSD", "contract_type": "perpetual_futures"},
        ])
        assert "XRPUSD" not in fetch_annualized_borrow(market)

    def test_exchange_failure_fails_open(self):
        class Broken:
            def products(self):
                raise RuntimeError("network down")

        # A cost refinement must never be the reason a path dies.
        assert fetch_annualized_borrow(Broken()) == {}