"""Behavioural tests for funding-cost modelling (A3).

These assert on the SIGN and the MAGNITUDE of money, because the two
failure modes that matter are a short being charged when it should be
PAID and a long being credited when it should be PAYING. Both produce
plausible-looking numbers, which is why they are tested rather than
assumed.
"""

from datetime import datetime, timezone

import pytest

from execution.funding import (
    boundaries_crossed,
    breakeven_move,
    fetch_annualized_funding,
    funding_cost,
    funding_horizon,
    intervals_per_year,
    line_for,
    per_interval_rate,
)

# Measured live from Delta /v2/products on 2026-10-04.
MEASURED = {
    "BTCUSD": 10.95,
    "ETHUSD": 10.95,
    "SOLUSD": 32.85,
    "DOGEUSD": 10.95,
}


def _ts(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(
        tzinfo=timezone.utc
    ).timestamp()


class TestSign:
    """Funding is a TRANSFER. Which side pays depends on the rate sign."""

    def test_long_pays_when_rate_positive(self):
        # BTCUSD measured at +10.95%/yr, 8h interval.
        r = funding_cost("BUY", MEASURED["BTCUSD"], 8, _ts("2026-10-01 00:00"),
                         _ts("2026-10-01 08:00"), notional_usd=1000.0)
        assert r["crossings"] == 1
        assert r["paid"] > 0, "a long pays when funding is positive"
        assert r["receives"] is False

    def test_short_RECEIVES_when_rate_positive(self):
        r = funding_cost("SELL", MEASURED["BTCUSD"], 8, _ts("2026-10-01 00:00"),
                         _ts("2026-10-01 08:00"), notional_usd=1000.0)
        assert r["crossings"] == 1
        assert r["paid"] < 0, "a short RECEIVES when funding is positive"
        assert r["receives"] is True

    def test_negative_rate_flips_which_side_pays(self):
        opened, closed = _ts("2026-10-01 00:00"), _ts("2026-10-01 08:00")
        long_paid = funding_cost("BUY", -10.95, 8, opened, closed,
                                 notional_usd=1000.0)
        short_paid = funding_cost("SELL", -10.95, 8, opened, closed,
                                  notional_usd=1000.0)
        assert long_paid["paid"] < 0, "negative rate pays the short"
        assert short_paid["paid"] > 0

    def test_long_and_short_are_exact_mirrors(self):
        """Zero-sum: what one side pays the other receives, to the cent."""
        opened, closed = _ts("2026-10-01 00:00"), _ts("2026-10-02 00:00")
        long_r = funding_cost("BUY", MEASURED["SOLUSD"], 8, opened, closed,
                              notional_usd=2500.0)
        short_r = funding_cost("SELL", MEASURED["SOLUSD"], 8, opened, closed,
                               notional_usd=2500.0)
        assert long_r["crossings"] == short_r["crossings"] == 3
        assert long_r["paid"] == pytest.approx(-short_r["paid"])


class TestMagnitude:
    """The annualised rate must be scaled correctly, not pasted in raw."""

    def test_annualised_is_divided_by_intervals_per_year(self):
        rate = per_interval_rate(10.95, 8)
        assert rate == pytest.approx(0.1095 / (365 * 3))

    def test_higher_interval_lowers_per_interval_cost(self):
        # Charged 8x more often at 1h, so each charge is 1/8 the size. The
        # direction matters: a wrong sign here would report a 1h product
        # as paying EIGHT times more per settlement than it does.
        fast = per_interval_rate(10.95, 1)
        slow = per_interval_rate(10.95, 8)
        assert slow == pytest.approx(fast * 8)

    def test_sol_funds_three_times_btc(self):
        """SOL measured 32.85 vs BTC 10.95 — 3x the annualised rate."""
        btc = per_interval_rate(MEASURED["BTCUSD"], 8)
        sol = per_interval_rate(MEASURED["SOLUSD"], 8)
        assert sol == pytest.approx(btc * 3.0, rel=1e-6)

    def test_one_crossing_costs_more_than_a_thousand_usd_notional(self):
        r = funding_cost("BUY", MEASURED["BTCUSD"], 8, _ts("2026-10-01 00:00"),
                         _ts("2026-10-01 08:00"), notional_usd=1000.0)
        # 10.95%/yr / 1095 intervals = 1.0e-4 -> $0.10 on $1000.
        assert r["paid"] == pytest.approx(0.10, rel=0.02)


class TestBoundaryCounting:
    def test_zero_when_closed_before_settlement(self):
        assert boundaries_crossed(
            _ts("2026-10-01 00:00"), _ts("2026-10-01 07:59"), 8
        ) == 0

    def test_counts_each_settlement_in_a_long_hold(self):
        # 00:00 -> 09:00 crosses the 08:00 settlement once.
        assert boundaries_crossed(
            _ts("2026-10-01 00:00"), _ts("2026-10-01 09:00"), 8
        ) == 1

    def test_opened_exactly_at_settlement_has_not_crossed_it(self):
        """(opened, closed] — opening AT the boundary is not a crossing."""
        assert boundaries_crossed(
            _ts("2026-10-01 08:00"), _ts("2026-10-01 09:00"), 8
        ) == 0

    def test_closed_exactly_at_settlement_has_paid_it(self):
        assert boundaries_crossed(
            _ts("2026-10-01 07:00"), _ts("2026-10-01 08:00"), 8
        ) == 1

    def test_one_hour_interval_counts_hourly_settlements(self):
        assert boundaries_crossed(
            _ts("2026-10-01 00:00"), _ts("2026-10-01 05:00"), 1
        ) == 5

    def test_zero_length_hold_crosses_nothing(self):
        assert boundaries_crossed(
            _ts("2026-10-01 00:00"), _ts("2026-10-01 00:00"), 8
        ) == 0


class TestUnknownIsNotZero:
    """None means unknown. 0.0 means free. They must never swap."""

    def test_unmeasured_symbol_returns_none_not_zero(self):
        r = funding_cost("BUY", None, 8, _ts("2026-10-01 00:00"),
                         _ts("2026-10-01 09:00"), notional_usd=1000.0)
        assert r["paid"] is None
        assert r["reason"]

    def test_no_crossings_is_a_real_zero(self):
        r = funding_cost("BUY", MEASURED["BTCUSD"], 8, _ts("2026-10-01 00:00"),
                         _ts("2026-10-01 07:00"), notional_usd=1000.0)
        assert r["paid"] == 0.0
        assert r["reason"] is None

    def test_missing_notional_is_unknown_not_free(self):
        r = funding_cost("BUY", MEASURED["BTCUSD"], 8, _ts("2026-10-01 00:00"),
                         _ts("2026-10-01 09:00"), notional_usd=None)
        assert r["paid"] is None

    def test_missing_interval_is_refused_not_defaulted(self):
        r = funding_cost("BUY", MEASURED["BTCUSD"], None,
                         _ts("2026-10-01 00:00"), _ts("2026-10-01 09:00"),
                         notional_usd=1000.0)
        assert r["paid"] is None

    def test_bad_side_is_reported_not_guessed(self):
        r = funding_cost("HODL", MEASURED["BTCUSD"], 8, _ts("2026-10-01 00:00"),
                         _ts("2026-10-01 09:00"), notional_usd=1000.0)
        assert r["paid"] is None

    def test_interval_must_be_positive(self):
        with pytest.raises(ValueError):
            intervals_per_year(0)

    def test_non_whole_hour_interval_is_rejected(self):
        """Delta settles on whole hours; 3h is not a funding schedule."""
        with pytest.raises(ValueError):
            boundaries_crossed(0.0, 100000.0, 3)


class TestHorizon:
    """Decision-time form: no exit known yet."""

    def test_expectation_is_linear_in_horizon(self):
        short = funding_horizon("BUY", MEASURED["BTCUSD"], 8, 1000.0, 4)
        long = funding_horizon("BUY", MEASURED["BTCUSD"], 8, 1000.0, 8)
        assert long["paid"] == pytest.approx(2 * short["paid"])

    def test_zero_horizon_costs_nothing(self):
        r = funding_horizon("BUY", MEASURED["BTCUSD"], 8, 1000.0, 0)
        assert r["paid"] == pytest.approx(0.0)

    def test_unmeasured_rate_gives_none(self):
        assert funding_horizon("BUY", None, 8, 1000.0, 8)["paid"] is None

    def test_breakeven_move_is_the_comparable_quantity(self):
        """A 3-6h hold: how big a move cancels funding entirely?"""
        b = breakeven_move(MEASURED["SOLUSD"], 8, 6)
        assert b == pytest.approx(abs(per_interval_rate(32.85, 8)) * 0.75)
        assert b is not None

    def test_breakeven_is_none_when_unmeasured(self):
        assert breakeven_move(None, 8, 6) is None


class TestFetchAndLine:
    def test_fetch_extracts_annualized_funding(self):
        class FakeMarket:
            def products(self):
                return {"result": [
                    {"symbol": "BTCUSD", "contract_type": "perpetual_futures",
                     "annualized_funding": 10.95},
                    {"symbol": "SOLUSD", "contract_type": "perpetual_futures",
                     "annualized_funding": 32.85},
                    {"symbol": "NOFEE", "contract_type": "perpetual_futures"},
                ]}

        rates = fetch_annualized_funding(FakeMarket())
        assert rates == {"BTCUSD": 10.95, "SOLUSD": 32.85}
        assert "NOFEE" not in rates

    def test_spot_and_option_rates_are_not_funding_rates(self):
        """Live /v2/products lists spot pairs and option series too.

        Spot BTC_INR carries annualized_funding 0.0. Accepting it would
        report a MEASURED zero funding cost for a spot pair that has no
        funding concept at all.
        """
        class FakeMarket:
            def products(self):
                return {"result": [
                    {"symbol": "BTCUSD", "contract_type": "perpetual_futures",
                     "annualized_funding": 10.95},
                    {"symbol": "BTC_INR", "contract_type": "spot",
                     "annualized_funding": 0.0},
                    {"symbol": "C-BTC-93000-301026",
                     "contract_type": "call_options", "annualized_funding": 10.95},
                ]}

        rates = fetch_annualized_funding(FakeMarket())
        assert rates == {"BTCUSD": 10.95}
        assert "BTC_INR" not in rates
        assert "C-BTC-93000-301026" not in rates

    def test_perpetual_reporting_zero_is_treated_as_unmeasured(self):
        """0.0 on a perpetual is no information, not a free carry."""
        class FakeMarket:
            def products(self):
                return {"result": [
                    {"symbol": "BTCUSD", "contract_type": "perpetual_futures",
                     "annualized_funding": 0.0},
                ]}

        assert fetch_annualized_funding(FakeMarket()) == {}

    def test_fetch_is_fail_open(self):
        class Broken:
            def products(self):
                raise RuntimeError("exchange down")

        assert fetch_annualized_funding(Broken()) == {}

    def test_line_reports_unknown_without_inventing_a_number(self):
        text = line_for({"paid": None, "reason": "not measured"})
        assert "unknown" in text
        assert "not measured" in text

    def test_line_distinguishes_paid_from_received(self):
        assert "RECEIVED" in line_for({"paid": -0.25, "crossings": 1})
        assert "paid" in line_for({"paid": 0.25, "crossings": 1})


class TestAgainstMeasuredScale:
    """The claim under test: funding can rival the round-trip fee."""

    def test_funding_on_a_6h_sol_hold_is_a_real_cost(self):
        from config.constants import DEFAULT_FEE_RATE

        round_trip_fee = DEFAULT_FEE_RATE * 2
        funding = funding_horizon("BUY", MEASURED["SOLUSD"], 8, 1.0, 6)["paid"]
        assert funding > 0
        # Measured scale: SOL at 32.85%/yr over 6h is ~0.0225% of notional
        # against a 0.118% round trip, i.e. funding is ~19% of the fee toll
        # for the worst-measured symbol. Material, not dominant -- stated
        # as the measured ratio rather than the "can exceed it" claim.
        assert funding / round_trip_fee == pytest.approx(0.1907, rel=0.01)
