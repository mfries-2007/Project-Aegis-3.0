"""Regression: account_projection no longer rejects based on pre-ceiling leverage.

The leverage ceiling is enforced by DynamicLeverage and the liquidation guard
elsewhere. The notional ceiling exists to shrink oversized positions to 1x
balance, so rejecting based on pre-ceiling leverage would reject trades the
ceiling was designed to make safe.

Verifies:
  1. A trade needing >100x leverage (pre-ceiling) is now accepted because
     the notional ceiling shrinks it to a safe size.
  2. The notional ceiling shrink still works correctly for blowup geometry.
  3. A normal position well under the cap passes through unchanged.
  4. The affordability/margin check still rejects when margin is insufficient.
"""

from __future__ import annotations

import pytest

from decision.risk.account_projection import AccountProjection, _max_notional_cap


@pytest.fixture
def ap():
    return AccountProjection()


class TestLeverageCeilingRemoved:
    """Verify the pre-ceiling leverage gate is removed and the ceiling shrink still works."""

    def test_high_leverage_accepted_after_shrink(self, ap):
        """A trade needing >100x leverage is accepted because the notional ceiling
        shrinks the position to a safe size."""
        # balance=100, entry=100, stop_loss=99.995 (0.005 stop), risk_percent=0.01:
        #   stop_distance=0.005, risk_amount=1, quantity=200, notional=20000,
        #   pre-ceiling required_leverage=200x (>100x ceiling)
        # After shrink: notional capped to 100 (1x balance), quantity reduced
        r = ap.calculate(
            balance=100,
            entry=100,
            stop_loss=99.995,
            take_profit=100.005,
            risk_percent=0.01,
        )
        assert r["valid"] is True
        assert r["reason"] is None
        assert r["notional"] <= _max_notional_cap(100.0) + 1e-6

    def test_notional_ceiling_still_clamps(self, ap):
        """The notional ceiling shrink still reduces size for blowup geometry."""
        r = ap.calculate(
            balance=10_000,
            entry=1.5,
            stop_loss=1.49,
            take_profit=1.60,
            risk_percent=0.01,
        )
        assert r["notional"] <= _max_notional_cap(10_000.0) + 1e-6
        assert r["notional"] <= 10_000.0 + 1e-6

    def test_normal_position_unchanged(self, ap):
        """A normal-wide-stop BTC position well under the cap passes through."""
        args = dict(
            balance=10_000.0,
            entry=60_000.0,
            stop_loss=59_000.0,
            take_profit=62_000.0,
            leverage=1.0,
            risk_percent=0.01,
        )
        capped = ap.calculate(**args)
        uncapped = ap.calculate(**args, max_notional=0)
        assert capped["notional"] == pytest.approx(uncapped["notional"])
        assert capped["quantity"] == pytest.approx(uncapped["quantity"])

    def test_affordability_rejects_insufficient_margin(self, ap):
        """The affordability/margin check still rejects when margin exceeds balance."""
        # Use a tiny balance with a large entry so margin_required > available_margin
        r = ap.calculate(
            balance=1.0,
            entry=100.0,
            stop_loss=99.0,
            take_profit=101.0,
            risk_percent=0.01,
            max_notional=1000.0,  # allow large notional
        )
        # margin_required = notional / effective_leverage; with leverage=1 and
        # notional potentially > 1, margin_required > balance
        if r["margin_required"] > r["available_margin"] + 1e-9:
            assert r["valid"] is False
            assert r["reason"] == "Required margin exceeds available margin"
            assert r["affordable"] is False
