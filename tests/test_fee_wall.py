"""Fee-to-risk wall: share math and the rejection boundary."""
from config.instruments import TAKER_FEE_WITH_GST
from decision.risk.fee_wall import (
    FEE_TO_RISK_MAX,
    clears_fee_wall,
    fee_share_of_risk,
)


def test_share_matches_closed_form():
    # 2 x taker(incl GST) x entry / stop_distance, quantity cancels.
    entry, dist = 64000.0, 300.0
    expected = 2.0 * TAKER_FEE_WITH_GST * entry / dist
    assert abs(fee_share_of_risk(entry, dist) - expected) < 1e-12


def test_share_is_quantity_independent():
    # The formula never sees quantity, but sanity: doubling distance
    # halves the share.
    a = fee_share_of_risk(64000.0, 300.0)
    b = fee_share_of_risk(64000.0, 600.0)
    assert abs(b - a / 2.0) < 1e-12


def test_clears_fee_wall_boundary():
    dist_at_threshold = 2.0 * TAKER_FEE_WITH_GST * 64000.0 / FEE_TO_RISK_MAX
    assert clears_fee_wall(64000.0, dist_at_threshold) is True
    assert clears_fee_wall(64000.0, dist_at_threshold * 0.99) is False


def test_wide_stops_clear_tight_stops_do_not():
    # A 15m-anchored swing stop on BTC (~0.5% of price) clears the wall
    # (share ~23.6%); a 1m-fallback stop (~0.1%) does not (share ~118%) —
    # the wall exists to reject that second cohort.
    assert clears_fee_wall(64000.0, 64000.0 * 0.005) is True
    assert clears_fee_wall(64000.0, 64000.0 * 0.001) is False


def test_zero_distance_refused():
    assert clears_fee_wall(64000.0, 0.0) is False
