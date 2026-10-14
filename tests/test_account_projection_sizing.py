"""Regression: the account-projection notional ceiling.

The risk-parity sizing formula (quantity = risk_amount / stop_distance)
explodes when stop_distance is tiny relative to entry -- a tight stop on a
low-priced coin -- producing five-figure notionals on a micro-live account.
That blowup is what poisoned the paper evidence store with 169k-unit /
$55k positions (DOGEUSD/XRPUSD outliers) and dominated per-symbol stats.

The ceiling caps notional at 1x account balance by default and scales
quantity down to match, so potential loss/profit stay self-consistent. A
cap can only ever reduce size, never enlarge it.
"""

import pytest

from decision.risk.account_projection import AccountProjection, _max_notional_cap


@pytest.fixture
def ap():
    return AccountProjection()


def _blowup(ap, **over):
    """The geometry that produced the recorded outlier: tight stop on a
    low-priced coin (XRPUSD ~1.50, stop 0.0024 away) at 1% risk of 10k."""
    args = dict(
        balance=10_000.0, entry=1.4964, stop_loss=1.4940,
        take_profit=1.60, leverage=15.0, risk_percent=0.01,
    )
    args.update(over)
    return ap.calculate(**args)


class TestNotionalCeiling:
    def test_default_cap_is_one_x_balance(self):
        assert _max_notional_cap(10_000.0) == pytest.approx(10_000.0)

    def test_blowup_geometry_is_clamped_to_balance(self, ap):
        res = _blowup(ap)
        # Uncapped this geometry yields ~$62k notional / ~41k units.
        assert res["notional"] == pytest.approx(10_000.0)
        assert res["notional"] <= _max_notional_cap(res["balance"]) + 1e-6

    def test_quantity_scales_down_with_notional(self, ap):
        capped = _blowup(ap)
        uncapped = _blowup(ap, max_notional=0)
        assert uncapped["notional"] > capped["notional"]
        # Quantity shrinks by the same ratio as notional (entry unchanged).
        ratio_notional = capped["notional"] / uncapped["notional"]
        ratio_qty = capped["quantity"] / uncapped["quantity"]
        assert ratio_qty == pytest.approx(ratio_notional, rel=1e-9)

    def test_normal_position_is_untouched(self, ap):
        """A wide-stop BTCUSD position well under the cap passes through
        identical to the legacy uncapped result."""
        args = dict(
            balance=10_000.0, entry=60_000.0, stop_loss=59_000.0,
            take_profit=62_000.0, leverage=1.0, risk_percent=0.01,
        )
        capped = ap.calculate(**args)
        uncapped = ap.calculate(**args, max_notional=0)
        assert capped["notional"] == pytest.approx(uncapped["notional"])
        assert capped["quantity"] == pytest.approx(uncapped["quantity"])

    def test_env_override_raises_ceiling(self, ap, monkeypatch):
        monkeypatch.setenv("AEGIS_MAX_NOTIONAL", "500")
        assert _max_notional_cap(10_000.0) == pytest.approx(500.0)
        res = _blowup(ap)
        assert res["notional"] == pytest.approx(500.0)

    def test_zero_max_notional_disables_cap(self, ap):
        res = _blowup(ap, max_notional=0)
        # Legacy path: far above the 1x-balance default.
        assert res["notional"] > _max_notional_cap(10_000.0)

    def test_cap_never_enlarges_position(self, ap):
        """Whatever the geometry, capping never yields a larger notional."""
        for entry, stop in ((1.4964, 1.4940), (0.09, 0.089), (60_000.0, 59_000.0)):
            capped = ap.calculate(
                balance=10_000.0, entry=entry, stop_loss=stop,
                take_profit=entry * 1.1, leverage=10.0, risk_percent=0.01,
            )
            uncapped = ap.calculate(
                balance=10_000.0, entry=entry, stop_loss=stop,
                take_profit=entry * 1.1, leverage=10.0, risk_percent=0.01,
                max_notional=0,
            )
            assert capped["notional"] <= uncapped["notional"] + 1e-9
            assert capped["notional"] <= 10_000.0 + 1e-6
