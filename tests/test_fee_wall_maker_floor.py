"""
Regression tests for the maker fee-wall arithmetic (2026-10-04).

TWO defects were found and fixed together, and both are invisible in a
smoke test because every value they produced was plausible:

1. `tools/maker_recost.py` re-derived the floors as `2 * maker / 0.25`,
   giving a 0.1888% maker floor where the gate's honest p=1.0 floor is
   0.3304%. It under-counted by 43% by pricing the EXIT leg as maker (an
   exit crosses the spread) and by assuming the rest always fills.

2. `decision/risk/fee_wall.round_trip_rate` applied
   `maker_fill_probability` only on the `entry_leg="rest"` branch, so
   `entry_leg="maker"` priced a GUARANTEED maker fill — exactly the
   inversion the module's own docstring warns about eleven lines above
   the branch. The floor was a flat 0.3304% at every probability.

These tests pin the documented table so the code and its stated intent
cannot drift apart again.
"""

import pytest

from decision.risk import fee_wall
from decision.risk.fee_wall import (
    ENTRY_MAKER, ENTRY_TAKER, FeeWallError, min_stop_fraction,
    round_trip_rate,
)

SYMBOL = "SOLUSD"


class TestProbabilityIsActuallyApplied:
    """Defect 2: `entry_leg="maker"` must honour the fill probability."""

    def test_maker_floor_varies_with_fill_probability(self):
        floors = [
            min_stop_fraction(
                SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=p
            )
            for p in (0.0, 0.5, 0.7, 1.0)
        ]
        assert floors[0] > floors[1] > floors[2] > floors[3], (
            f"the maker floor must fall as the fill probability rises; "
            f"got {[round(f*100, 4) for f in floors]} — a flat floor means "
            f"the probability is being ignored, which prices a guaranteed "
            f"maker fill that never happens"
        )

    def test_zero_fill_probability_degrades_to_the_taker_wall(self):
        # p=0 means every rest is crossed and taken at taker, so the maker
        # view must equal the legacy taker wall EXACTLY. This is the
        # strongest available check that p is wired through.
        assert min_stop_fraction(
            SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=0.0
        ) == pytest.approx(min_stop_fraction(SYMBOL), rel=1e-12)

    def test_certain_fill_probability_is_the_cheapest_floor(self):
        one = min_stop_fraction(
            SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=1.0
        )
        zero = min_stop_fraction(
            SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=0.0
        )
        assert one < zero

    def test_round_trip_matches_hand_arithmetic(self):
        # p * maker + (1 - p) * taker, plus a taker exit.
        from config.instruments import fee_rate

        taker = fee_rate(SYMBOL, ENTRY_TAKER)
        maker = fee_rate(SYMBOL, ENTRY_MAKER)
        for p in (0.0, 0.3, 0.7, 1.0):
            expected = p * maker + (1.0 - p) * taker + taker
            actual = round_trip_rate(
                SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=p,
                exit_leg=ENTRY_TAKER,
            )
            assert actual == pytest.approx(expected, rel=1e-12)

    def test_maker_and_rest_agree(self):
        # Two names for one intent: a post-only rest filling at maker with
        # probability p. They must not price differently.
        for p in (0.0, 0.5, 1.0):
            maker = round_trip_rate(
                SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=p
            )
            rest = round_trip_rate(
                SYMBOL, entry_leg="rest", maker_fill_probability=p
            )
            assert maker == pytest.approx(rest, rel=1e-12)

    def test_out_of_range_probability_still_raises(self):
        for bad in (-0.01, 1.01):
            with pytest.raises(FeeWallError):
                round_trip_rate(
                    SYMBOL, entry_leg=ENTRY_MAKER,
                    maker_fill_probability=bad,
                )


class TestDocumentedTableHolds:
    """The module docstring states a table; assert the code produces it."""

    def test_documented_floors(self):
        # From decision/risk/fee_wall.py's docstring:
        #   p=0.00 -> 0.4720%   p=0.50 -> 0.4012%
        #   p=0.70 -> 0.3729%   p=1.00 -> 0.3304%
        expected = {0.0: 0.004720, 0.5: 0.004012, 0.7: 0.003729,
                    1.0: 0.003304}
        for p, want in expected.items():
            got = min_stop_fraction(
                SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=p
            )
            assert got == pytest.approx(want, rel=1e-4), (
                f"p={p}: docstring says {want*100:.4f}%, code gives "
                f"{got*100:.4f}%"
            )

    def test_taker_floor_unchanged(self):
        assert min_stop_fraction(SYMBOL) == pytest.approx(
            0.004720, rel=1e-9
        )


class TestMakerRecostDelegates:
    """Defect 1: the measurement tool must not re-derive the gate."""

    def test_recost_floors_match_the_gate(self):
        from tools import maker_recost

        report_taker = maker_recost.min_stop_fraction(SYMBOL)
        report_maker = maker_recost.min_stop_fraction(
            SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=0.7
        )
        assert report_taker == pytest.approx(
            min_stop_fraction(SYMBOL), rel=1e-12
        )
        assert report_maker == pytest.approx(
            min_stop_fraction(
                SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=0.7
            ),
            rel=1e-12,
        )

    def test_recost_imports_the_gate_not_a_copy(self):
        # If maker_recost ever re-introduces a local FEE_TO_RISK_MAX the
        # two can silently diverge again. It must import, not shadow.
        import tools.maker_recost as mr

        source = open(mr.__file__, encoding="utf-8").read()
        assert "from decision.risk.fee_wall import" in source
        assert "FEE_TO_RISK_MAX = 0.25" not in source, (
            "maker_recost must not define its own FEE_TO_RISK_MAX — that "
            "duplication is the defect being guarded against"
        )

    def test_recost_floor_is_not_the_naive_formula(self):
        """The old bug produced 0.1888%; it must never come back."""
        from tools import maker_recost
        from config.instruments import fee_rate

        naive = 2.0 * fee_rate(SYMBOL, ENTRY_MAKER) / fee_wall.FEE_TO_RISK_MAX
        actual = maker_recost.min_stop_fraction(
            SYMBOL, entry_leg=ENTRY_MAKER, maker_fill_probability=1.0
        )
        assert actual != pytest.approx(naive, rel=1e-6), (
            "maker_recost is computing the naive 2*maker/0.25 floor again "
            "— it must delegate to fee_wall.min_stop_fraction"
        )
        assert actual > naive, (
            "the honest floor is strictly worse than the naive one: the "
            "naive version prices a maker exit and a guaranteed fill"
        )