"""
Maker-aware fee wall: the floor moves, the defaults do not.

The change under test (decision/risk/fee_wall.py + the two geometry
clamps + the three decision-engine call sites) is only trustworthy if
two things hold, and this file tests both rather than the feature:

1. EVERYTHING DEFAULTS TO UNCHANGED. With no fill probability
   configured, the stop floor is the taker floor and every stop is
   byte-identical. A maker-aware wall that quietly moved the default
   would invalidate every backtest export already on disk.

2. THE FLOOR IS THE EXPECTED ROUND TRIP, NOT 2 x maker. The exit leg
   stays taker (a stop and a target are both marketable) and a rest
   that gets crossed is cancelled and TAKEN at taker. Pricing either
   as maker admits trades that can pay 0.357 of risk against a 0.25
   budget — the wall inverted.

Both are easy to state and easy to get wrong, which is why they are
pinned here against closed-form arithmetic rather than against the
implementation's own output.
"""

import pytest

from config.instruments import MAKER_FEE_WITH_GST, TAKER_FEE_WITH_GST, fee_rate
from decision.risk.fee_wall import (
    ENTRY_MAKER,
    ENTRY_REST,
    ENTRY_TAKER,
    FEE_TO_RISK_MAX,
    FeeWallError,
    clears_fee_wall,
    fee_share_of_risk,
    min_stop_fraction,
    required_fill_probability,
    round_trip_rate,
)

LEGACY_TAKER_FLOOR = 2.0 * TAKER_FEE_WITH_GST / FEE_TO_RISK_MAX
# The number the request asked for: a maker ENTRY (not a maker round
# trip) with a taker EXIT.
MAKER_ENTRY_FLOOR = (MAKER_FEE_WITH_GST + TAKER_FEE_WITH_GST) / FEE_TO_RISK_MAX


class TestLegacyPathUnchanged:
    """The two-argument API must be the pre-maker wall, exactly."""

    def test_fee_share_is_bit_identical_to_pre_maker_expression(self):
        # Exact equality, not approximate: the exports on disk were
        # produced by the old expression and must stay reproducible.
        for entry in (1.0, 100.0, 254.3, 64000.0, 1e6):
            for distance in (0.1, 1.0, 300.0, 254.3, 10000.0):
                legacy = 2.0 * TAKER_FEE_WITH_GST * entry / distance
                assert fee_share_of_risk(entry, distance) == legacy

    def test_two_arg_calls_take_no_kwargs(self):
        # The signature must not have grown a REQUIRED argument.
        assert clears_fee_wall(64000.0, 64000.0 * 0.005) is True
        assert clears_fee_wall(64000.0, 64000.0 * 0.001) is False
        assert clears_fee_wall(64000.0, 0.0) is False

    def test_default_floor_is_the_legacy_floor(self):
        assert min_stop_fraction() == LEGACY_TAKER_FLOOR

    def test_default_round_trip_is_taker_taker(self):
        assert round_trip_rate() == 2.0 * TAKER_FEE_WITH_GST


class TestMakerFloorArithmetic:
    def test_maker_entry_floor_is_the_requested_value(self):
        # 0.3304% of price, NOT the 0.1888% a 2 x maker round trip
        # would give. The exit leg is taker.
        #
        # `maker_fill_probability=1.0` is not decoration and it was
        # previously missing, which made this test assert the fee-leg
        # trap: at the default p=0.0 a maker rest never fills, so the
        # entry leg is charged TAKER and the "maker floor" silently
        # equals the taker floor. Two tests below this one
        # (test_rest_at_p_zero_equals_the_taker_floor) pins exactly that
        # behaviour, so the two could never both hold. Asking for a
        # maker entry means saying the fill probability.
        assert MAKER_ENTRY_FLOOR == pytest.approx(0.003304, abs=1e-6)
        assert min_stop_fraction(
            entry_leg=ENTRY_MAKER, maker_fill_probability=1.0
        ) == pytest.approx(
            MAKER_ENTRY_FLOOR, abs=1e-12
        )

    def test_a_maker_entry_at_p_zero_is_the_taker_floor(self):
        """The trap itself, pinned from the other side.

        This is what `min_stop_fraction(entry_leg=ENTRY_MAKER)` used to
        be assumed to mean. It does not mean it: at p=0 the maker leg
        costs the taker rate, so a caller who forgets the probability
        overstates the maker floor by ~43% and concludes no maker
        geometry is viable when plenty of it is.
        """
        assert min_stop_fraction(entry_leg=ENTRY_MAKER) == pytest.approx(
            LEGACY_TAKER_FLOOR, abs=1e-12
        )
        assert min_stop_fraction(entry_leg=ENTRY_MAKER) > (
            min_stop_fraction(
                entry_leg=ENTRY_MAKER, maker_fill_probability=1.0
            )
        )

    def test_pure_maker_round_trip_is_the_wrong_number(self):
        # Guards the specific mistake: 2 x maker is cheaper than any
        # real schedule, so the wall would admit trades that then pay
        # more than the budget allows.
        naive = 2.0 * MAKER_FEE_WITH_GST / FEE_TO_RISK_MAX
        assert naive < MAKER_ENTRY_FLOOR
        # A stop sized to the naive floor pays this share of risk when
        # the entry is actually taken at taker:
        share = 2.0 * TAKER_FEE_WITH_GST / naive
        assert share > FEE_TO_RISK_MAX

    def test_rest_at_p_one_equals_maker_entry(self):
        assert min_stop_fraction(
            entry_leg=ENTRY_REST, maker_fill_probability=1.0
        ) == pytest.approx(MAKER_ENTRY_FLOOR, abs=1e-12)

    def test_rest_at_p_zero_equals_the_taker_floor(self):
        assert min_stop_fraction(
            entry_leg=ENTRY_REST, maker_fill_probability=0.0
        ) == pytest.approx(LEGACY_TAKER_FLOOR, abs=1e-12)

    def test_expected_rate_is_linear_in_p(self):
        taker = TAKER_FEE_WITH_GST
        maker = MAKER_FEE_WITH_GST
        for p in (0.0, 0.25, 0.5, 0.7, 1.0):
            expected = p * maker + (1.0 - p) * taker + taker
            assert round_trip_rate(
                entry_leg=ENTRY_REST, maker_fill_probability=p
            ) == pytest.approx(expected, abs=1e-15)

    def test_floor_is_monotonic_in_p(self):
        floors = [
            min_stop_fraction(entry_leg=ENTRY_REST, maker_fill_probability=p)
            for p in (0.0, 0.25, 0.5, 0.75, 1.0)
        ]
        assert floors == sorted(floors, reverse=True)

    def test_wall_admits_the_maker_band_and_refuses_below_it(self):
        entry = 64000.0
        floor = min_stop_fraction(entry_leg=ENTRY_REST, maker_fill_probability=1.0)
        stop_at_floor = entry * floor
        assert clears_fee_wall(
            entry, stop_at_floor,
            entry_leg=ENTRY_REST, maker_fill_probability=1.0,
        ) is True
        assert clears_fee_wall(
            entry, stop_at_floor * 0.99,
            entry_leg=ENTRY_REST, maker_fill_probability=1.0,
        ) is False

    def test_the_band_the_maker_floor_opens(self):
        # Geometry between the maker floor and the taker floor: refused
        # on taker, admitted on a filled maker entry. This is the
        # entire size of the lever.
        entry = 64000.0
        between = entry * (LEGACY_TAKER_FLOOR + MAKER_ENTRY_FLOOR) / 2.0
        assert clears_fee_wall(entry, between) is False
        assert clears_fee_wall(
            entry, between,
            entry_leg=ENTRY_REST, maker_fill_probability=1.0,
        ) is True

    def test_partial_fill_does_not_get_the_full_maker_floor(self):
        # p=0.5 must NOT admit the geometry that p=1.0 admits: half of
        # those rests are crossed and taken at taker.
        entry = 64000.0
        stop = entry * min_stop_fraction(
            entry_leg=ENTRY_REST, maker_fill_probability=1.0
        )
        assert clears_fee_wall(
            entry, stop,
            entry_leg=ENTRY_REST, maker_fill_probability=1.0,
        ) is True
        assert clears_fee_wall(
            entry, stop,
            entry_leg=ENTRY_REST, maker_fill_probability=0.5,
        ) is False


class TestValidation:
    def test_unknown_entry_leg_raises(self):
        with pytest.raises(FeeWallError):
            round_trip_rate(entry_leg="watchful")

    def test_probability_out_of_range_raises(self):
        with pytest.raises(FeeWallError):
            round_trip_rate(entry_leg=ENTRY_REST, maker_fill_probability=1.5)
        with pytest.raises(FeeWallError):
            round_trip_rate(entry_leg=ENTRY_REST, maker_fill_probability=-0.1)

    def test_symbol_resolves_to_the_same_rate_today(self):
        # symbol-aware plumbing is live; every listed instrument shares
        # one tier, so it must not have moved a number.
        for symbol in ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD"):
            assert round_trip_rate(symbol) == 2.0 * fee_rate(symbol, "taker")

    def test_zero_distance_still_refused(self):
        assert fee_share_of_risk(64000.0, 0.0) is None
        assert clears_fee_wall(64000.0, 0.0) is False
        assert clears_fee_wall(
            64000.0, 0.0, entry_leg=ENTRY_REST, maker_fill_probability=1.0
        ) is False


class TestGeometryClamps:
    """The clamp is what actually sets the stop distance."""

    def test_scalp_clamp_default_is_unchanged(self):
        from decision.risk.scalp_geometry import (
            MIN_VIABLE_STOP_FRACTION,
            scalp_stop_loss,
        )

        # Omitting the override must give the historical taker stop.
        atr = 64.0
        quiet = 2.2 * atr  # 0.22% of a 64000 entry: below every floor
        entry = 64000.0
        assert scalp_stop_loss("BUY", entry, atr) == pytest.approx(
            entry - entry * MIN_VIABLE_STOP_FRACTION
        )
        assert quiet < entry * MIN_VIABLE_STOP_FRACTION

    def test_maker_clamp_produces_the_maker_floor(self):
        from decision.risk.scalp_geometry import scalp_stop_loss

        entry, atr = 64000.0, 64.0
        stop = scalp_stop_loss(
            "BUY", entry, atr, min_stop_fraction=MAKER_ENTRY_FLOOR
        )
        assert abs(entry - stop) / entry == pytest.approx(
            MAKER_ENTRY_FLOOR, rel=1e-9
        )

    def test_swing_clamp_is_leg_aware_too(self):
        from decision.risk.swing_geometry import swing_stop_loss

        entry, atr = 64000.0, 64.0
        taker_stop = swing_stop_loss("BUY", entry, atr)
        maker_stop = swing_stop_loss(
            "BUY", entry, atr, min_stop_fraction=MAKER_ENTRY_FLOOR
        )
        assert abs(entry - maker_stop) < abs(entry - taker_stop)

    def test_wide_atr_stop_is_not_narrowed_by_the_floor(self):
        # The floor is a FLOOR. A volatile regime's ATR stop is wider
        # and must survive untouched in both modes.
        from decision.risk.scalp_geometry import scalp_stop_loss

        entry, atr = 64000.0, 600.0
        assert 2.2 * atr > entry * MAKER_ENTRY_FLOOR
        assert scalp_stop_loss("BUY", entry, atr) == pytest.approx(
            entry - 2.2 * atr
        )
        assert scalp_stop_loss(
            "BUY", entry, atr, min_stop_fraction=MAKER_ENTRY_FLOOR
        ) == pytest.approx(entry - 2.2 * atr)

    def test_floor_never_produces_a_looser_stop(self):
        from decision.risk.scalp_geometry import scalp_stop_loss

        entry, atr = 64000.0, 600.0
        loose = scalp_stop_loss(
            "BUY", entry, atr, min_stop_fraction=0.02
        )
        assert loose == pytest.approx(entry - 2.2 * atr)


class TestEngineWiring:
    """The decision engine's leg resolution."""

    def test_unconfigured_process_takes_the_legacy_path(self):
        import os

        from decision import decision_engine as engine

        previous = os.environ.pop("AEGIS_MAKER_FILL_PROBABILITY", None)
        try:
            assert engine._maker_stop_floor("BTCUSD", {}, 64000.0, 100.0) == (
                None, None
            )
            assert engine._maker_wall_kwargs(None) == {}
        finally:
            if previous is not None:
                os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = previous

    def test_resting_candidate_gets_the_maker_floor(self, monkeypatch):
        from decision import decision_engine as engine

        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "0.7")
        floor, probability = engine._maker_stop_floor(
            "BTCUSD", {"side": "BUY", "rest_level": 63900.0}, 64000.0, 100.0
        )
        assert probability == 0.7
        assert floor == pytest.approx(
            min_stop_fraction(
                "BTCUSD", entry_leg=ENTRY_REST, maker_fill_probability=0.7
            )
        )
        assert floor < LEGACY_TAKER_FLOOR

    def test_non_resting_candidate_stays_on_the_taker_floor(
        self, monkeypatch
    ):
        from decision import decision_engine as engine

        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "1.0")
        # rest_level AT price -> take-if-crossed -> pays taker.
        assert engine._maker_stop_floor(
            "BTCUSD", {"side": "BUY", "rest_level": 64000.0}, 64000.0, 100.0
        ) == (None, None)

    def test_a_level_further_than_1_5_atr_does_not_rest(self, monkeypatch):
        from decision import decision_engine as engine

        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "1.0")
        # 300 points below with a 100 ATR is 3 ATR: stale, take instead.
        assert engine._maker_stop_floor(
            "BTCUSD", {"side": "BUY", "rest_level": 63700.0}, 64000.0, 100.0
        ) == (None, None)

    def test_backtest_is_excluded(self, monkeypatch):
        """The engine owns fills per trade; the wall must not second-guess."""
        from decision import decision_engine as engine

        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "1.0")
        assert engine._maker_stop_floor(
            "BTCUSD", {"side": "BUY", "rest_level": 63900.0},
            64000.0, 100.0, backtest=True,
        ) == (None, None)

    def test_wall_kwargs_carry_the_probability_not_the_floor(
        self, monkeypatch
    ):
        # Regression guard for the bug where the stop FRACTION was
        # passed where the fill PROBABILITY belonged: the numbers are
        # similar (~0.0037 vs ~0.37) so it would have gone unnoticed.
        from decision import decision_engine as engine

        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "0.7")
        _, probability = engine._maker_stop_floor(
            "BTCUSD", {"side": "BUY", "rest_level": 63900.0}, 64000.0, 100.0
        )
        kwargs = engine._maker_wall_kwargs(probability)
        assert kwargs["maker_fill_probability"] == 0.7
        assert 0.1 < kwargs["maker_fill_probability"] < 1.0
        # And the wall those kwargs produce must be the p=0.7 wall.
        entry = 64000.0
        floor = min_stop_fraction("BTCUSD", **kwargs)
        assert clears_fee_wall(entry, entry * floor, "BTCUSD", **kwargs) is True

    def test_a_typo_raises_rather_than_reading_as_never(self, monkeypatch):
        from decision import decision_engine as engine

        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "high")
        with pytest.raises(ValueError):
            engine._maker_fill_probability()

    def test_out_of_range_raises(self, monkeypatch):
        from decision import decision_engine as engine

        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "7")
        with pytest.raises(ValueError):
            engine._maker_fill_probability()


class TestRequiredFillProbability:
    """
    The inverse of the floor: how often a rest must fill for a given
    geometry to pay for itself.

    This exists because asking a maker-admitted trade whether it clears
    the TAKER wall is not a measurement. It is false by definition --
    the trade is narrower than a taker round trip can carry -- so any
    report presenting that as evidence is quoting the floor back at
    itself. The rate the geometry demands is the number that is
    actually a fact about the tape.
    """

    def test_taker_floor_needs_no_fills(self):
        # Already covered at p=0: the geometry is at or beyond the
        # taker floor, so it pays without any maker fill at all.
        assert required_fill_probability(100.0, LEGACY_TAKER_FLOOR * 100.0) == 0.0

    def test_wider_than_the_taker_floor_needs_no_fills(self):
        assert required_fill_probability(100.0, 10.0) == 0.0

    def test_true_maker_floor_demands_a_perfect_rate(self):
        # At exactly the maker-entry floor the blended schedule equals
        # the maker round trip, so only p=1 clears -- which is
        # unreachable, and the function says so rather than clamping.
        assert required_fill_probability(100.0, MAKER_ENTRY_FLOOR * 100.0) is None

    def test_tighter_than_the_maker_floor_is_unpayable(self):
        assert required_fill_probability(100.0, MAKER_ENTRY_FLOOR * 0.99 * 100.0) is None

    def test_the_naive_two_maker_floor_is_unpayable(self):
        # 0.1888% prices the EXIT as maker. No fill rate saves it,
        # because the exit is not the thing that gets to fill.
        naive = 2.0 * MAKER_FEE_WITH_GST / FEE_TO_RISK_MAX
        assert required_fill_probability(100.0, naive * 100.0) is None

    def test_p_seven_band_demands_seven_tenths(self):
        # The floor built at p=0.70 demands p=0.70 back, to rounding.
        stop = min_stop_fraction(
            entry_leg=ENTRY_REST, maker_fill_probability=0.70,
        ) * 100.0
        assert required_fill_probability(100.0, stop) == pytest.approx(0.70, abs=1e-4)

    def test_the_answer_clears_at_p_and_fails_just_below(self):
        # The real property: the returned rate is the boundary.
        for stop_frac in (0.0035, 0.0039, 0.0044):
            distance = stop_frac * 100.0
            p = required_fill_probability(100.0, distance)
            assert p is not None and 0.0 < p < 1.0
            assert clears_fee_wall(
                100.0, distance, entry_leg=ENTRY_REST,
                maker_fill_probability=p,
            ) is True
            assert clears_fee_wall(
                100.0, distance, entry_leg=ENTRY_REST,
                maker_fill_probability=p - 0.005,
            ) is False

    def test_monotonic_in_stop_distance(self):
        # A wider stop is a cheaper requirement, never a dearer one.
        # Every stop here sits above the maker-entry floor, so each one
        # is answerable at all -- below it the answer is None.
        rates = [
            required_fill_probability(100.0, frac * 100.0)
            for frac in (0.0035, 0.0037, 0.0041, 0.0045)
        ]
        assert all(rate is not None for rate in rates)
        assert rates == sorted(rates, reverse=True)

    def test_independent_of_price_scale(self):
        # The fee share is quantity- and price-independent; so is its
        # inverse, which is what lets it be a per-strategy constant.
        stop_frac = 0.0040
        a = required_fill_probability(100.0, stop_frac * 100.0)
        b = required_fill_probability(94000.0, stop_frac * 94000.0)
        assert a == pytest.approx(b, rel=1e-12)

    def test_symbol_aware_path_agrees_with_the_shared_constants(self):
        assert required_fill_probability(
            100.0, 0.0040 * 100.0, symbol="BTCUSD",
        ) == pytest.approx(
            required_fill_probability(100.0, 0.0040 * 100.0), rel=1e-12,
        )

    def test_zero_distance_is_unpayable(self):
        assert required_fill_probability(100.0, 0.0) is None

    def test_negative_distance_is_unpayable(self):
        assert required_fill_probability(100.0, -5.0) is None

    def test_non_positive_price_is_unpayable(self):
        assert required_fill_probability(0.0, 4.0) is None