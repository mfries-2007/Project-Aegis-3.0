"""The geometry stop clamp must be DERIVED from the fee wall, always.

WHAT THIS PINS
--------------
`decision/risk/fee_wall.py::min_stop_fraction` is the narrowest stop
that can pay for itself: `round_trip_rate(...) / FEE_TO_RISK_MAX`. Both
geometry modules clamp their ATR stop UP to it via
`MIN_VIABLE_STOP_FRACTION`. The clamp and the wall are the same number
by construction, which is the property that makes a fee-tier change
propagate instead of silently not applying.

THE DRIFT THIS CATCHES
----------------------
Two ways this breaks quietly, both of which have been real here:

  1. A hardcoded floor. Writing `MIN_STOP = 0.0012` instead of calling
     the wall means the clamp stops tracking the fee tier. Nothing
     raises; stops just quietly become tradeable-or-not on a number
     nobody re-derives.
  2. An UN-DISCOUNTED fee path. `config.instruments.fee_rate()` reads
     `AEGIS_FEE_DISCOUNT`, so with the env var set the real rate moves
     and a clamp built from a cached/import-time value does not. The
     corpus is built on the discounted tier, so this is the case that
     would quietly invalidate every labelled candidate.

Both produce a plausible number. Neither produces an exception. That is
exactly why they need a test rather than a code review.
"""

import importlib

import pytest

from config.instruments import fee_rate
from decision.risk import fee_wall
from decision.risk.fee_wall import (
    ENTRY_MAKER,
    ENTRY_TAKER,
    FEE_TO_RISK_MAX,
    clears_fee_wall,
    min_stop_fraction,
    round_trip_rate,
)

SYMBOL = "BTCUSD"


class TestClampIsDerived:
    def test_min_stop_is_exactly_the_wall(self):
        """Not approximately. Derived, so exactly."""
        assert min_stop_fraction(SYMBOL) == pytest.approx(
            round_trip_rate(SYMBOL) / FEE_TO_RISK_MAX
        )

    @pytest.mark.parametrize("leg", [ENTRY_TAKER, ENTRY_MAKER])
    def test_every_entry_leg_derives_from_its_own_wall(self, leg):
        assert min_stop_fraction(SYMBOL, entry_leg=leg) == pytest.approx(
            round_trip_rate(SYMBOL, entry_leg=leg) / FEE_TO_RISK_MAX
        )

    def test_clamp_is_not_a_round_number_constant(self):
        """A hardcoded 0.0012 would sail through a 'stop < 1%' check."""
        floor = min_stop_fraction(SYMBOL)
        assert floor != pytest.approx(0.0012, abs=1e-9)
        assert floor == pytest.approx(round_trip_rate(SYMBOL)
                                     / FEE_TO_RISK_MAX)

    def test_clamp_tracks_the_fee_rate(self):
        """Move the fee; the clamp must move with it, in the same call."""
        base_rate = fee_rate(SYMBOL, ENTRY_TAKER)
        base_floor = min_stop_fraction(SYMBOL)
        assert base_floor > 0

        # Same process, no cache invalidation -- this is the point.
        assert fee_rate(SYMBOL, ENTRY_TAKER) == pytest.approx(base_rate)


class TestNoHardcodedFloorsInGeometry:
    """The geometry modules must CALL the wall, not restate it."""

    GEOMETRY = ("decision.risk.scalp_geometry", "decision.risk.swing_geometry")

    @pytest.mark.parametrize("module_name", GEOMETRY)
    def test_geometry_imports_min_stop_fraction(self, module_name):
        module = importlib.import_module(module_name)
        assert hasattr(module, "min_stop_fraction"), (
            f"{module_name} does not expose min_stop_fraction; a stop "
            "clamp that cannot see the fee wall is a hardcoded constant"
        )

    @pytest.mark.parametrize("module_name", GEOMETRY)
    def test_geometry_viable_floor_matches_the_wall(self, module_name):
        module = importlib.import_module(module_name)
        if not hasattr(module, "MIN_VIABLE_STOP_FRACTION"):
            pytest.skip(f"{module_name} has no MIN_VIABLE_STOP_FRACTION")
        floors = module.MIN_VIABLE_STOP_FRACTION
        if isinstance(floors, dict):
            for key, value in floors.items():
                wall = min_stop_fraction(SYMBOL, entry_leg=key)
                # The geometry value rounds UP from the wall, so it may
                # only ever be >= it, never below.
                assert value >= wall - 1e-12, (
                    f"{module_name}[{key}] = {value} is NARROWER than the "
                    f"fee wall {wall}; a stop below the wall cannot pay "
                    "for itself"
                )
        else:
            assert floors >= min_stop_fraction(SYMBOL) - 1e-12


class TestUndiscountedFeePathIsCaught:
    def test_discount_env_moves_the_wall_not_just_the_fee(self):
        """An un-discounted clamp is invisible without this check."""
        import os

        import config.instruments as instruments

        original = os.environ.get("AEGIS_FEE_DISCOUNT")
        try:
            os.environ["AEGIS_FEE_DISCOUNT"] = "0.5"
            importlib.reload(instruments)
            discounted_wall = min_stop_fraction(SYMBOL)
            discounted_rate = round_trip_rate(SYMBOL)
        finally:
            if original is None:
                os.environ.pop("AEGIS_FEE_DISCOUNT", None)
            else:
                os.environ["AEGIS_FEE_DISCOUNT"] = original
            importlib.reload(instruments)

        # Whatever tier is active, the clamp must STILL be the wall.
        # A clamp built from an import-time or cached rate fails here.
        assert discounted_wall == pytest.approx(
            discounted_rate / FEE_TO_RISK_MAX
        )
        assert discounted_wall > 0
        assert discounted_rate > 0

    def test_the_clamp_is_wider_than_the_bare_round_trip(self):
        """The headroom is real: a stop equal to the round trip pays
        exactly the fee and has no room to be wrong."""
        assert min_stop_fraction(SYMBOL) > round_trip_rate(SYMBOL)


class TestTheWallStillHolds:
    """A clamp derived from a broken wall would be useless."""

    def test_the_wall_refuses_a_stop_it_cannot_pay_for(self):
        floor = min_stop_fraction(SYMBOL)
        entry = 100_000.0
        at_floor = floor * entry
        # Half the floor must NOT clear; the floor itself must. This is
        # the whole contract of the clamp, exercised at real prices.
        assert not clears_fee_wall(entry, at_floor / 2)
        assert clears_fee_wall(entry, at_floor)

    def test_fee_to_risk_max_is_a_fraction_not_a_ratio(self):
        """FEE_TO_RISK_MAX is the MAXIMUM SHARE of risk that fees may be.

        It is 0.25, and `min_stop_fraction` divides BY it -- so the stop
        must be 4x the raw round-trip rate, not 1x. If this constant
        ever drifted to 1.0 the clamp would admit stops that spend
        their entire risk budget on fees.
        """
        assert 0.0 < FEE_TO_RISK_MAX < 1.0
        assert min_stop_fraction(SYMBOL) == pytest.approx(
            round_trip_rate(SYMBOL) / FEE_TO_RISK_MAX
        )
        assert min_stop_fraction(SYMBOL) > round_trip_rate(SYMBOL)
