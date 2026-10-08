"""
Acceptance tests for `decision/risk/regime_sizing.py` (item [3] of
docs/IMPLEMENTATION_PLAN_2026_10_04.md).

The plan's three requirements are each a test class below:

  1. multiplier is exactly 1.0 at baseline;
  2. bounded below by a NAMED floor;
  3. an unchanged-volatility series reproduces the fixed-fraction result
     EXACTLY — the no-op property that stops this from being a silent
     re-weighting of every historical backtest.
"""

import pytest

from decision.risk.regime_sizing import (
    MAX_MULTIPLIER, MIN_MULTIPLIER, VOL_EXPONENT,
    conditional_risk_percent, regime_multiplier, volatility_ratio,
)


class TestNoOpAtBaseline:
    """Requirements 1 and 3: this must be a no-op on a normal tape."""

    def test_multiplier_is_exactly_one_at_baseline(self):
        for level in (0.0003, 0.003, 0.03, 0.3, 3.0):
            out = regime_multiplier(level, level)
            assert out["multiplier"] == 1.0, (
                f"at baseline ({level}) the multiplier must be exactly 1.0, "
                f"got {out['multiplier']}"
            )
            assert out["clamped"] is False

    def test_conditional_risk_reproduces_fixed_fraction_exactly(self):
        # THE critical test: feeding this into PositionSize must produce
        # the same quantity as not feeding it at all.
        from decision.risk.position_size import PositionSize

        sizer = PositionSize()
        args = dict(balance=1000.0, entry=100.0, stop_loss=99.0)
        fixed = sizer.calculate(**args, risk_percent=0.01)

        conditional = conditional_risk_percent(0.01, 0.03, 0.03)
        assert conditional["risk_percent"] == pytest.approx(0.01, rel=0.0)
        assert sizer.calculate(
            **args, risk_percent=conditional["risk_percent"]
        ) == fixed, (
            "at baseline the conditional path must produce the EXACT same "
            "quantity as the fixed path — otherwise this module silently "
            "rewrites every historical backtest"
        )


class TestDirectionAndBounds:
    """Requirement 2: the floor is a named constant and it binds."""

    def test_high_volatility_shrinks_size(self):
        assert regime_multiplier(0.06, 0.03)["multiplier"] < 1.0

    def test_low_volatility_grows_size(self):
        assert regime_multiplier(0.015, 0.03)["multiplier"] > 1.0

    def test_floor_binds_on_extreme_spike(self):
        out = regime_multiplier(1000.0, 0.03)
        assert out["multiplier"] == MIN_MULTIPLIER
        assert out["clamped"] is True
        assert out["reason"] == "ratio_above_cap"

    def test_ceiling_binds_on_dead_flat_tape(self):
        out = regime_multiplier(1e-9, 0.03)
        assert out["multiplier"] == MAX_MULTIPLIER
        assert out["clamped"] is True
        assert out["reason"] == "ratio_below_floor"

    def test_never_zero_so_it_cannot_become_do_not_trade(self):
        # A multiplier of 0 would convert "shrink size" into "stop
        # trading" — a strategy decision disguised as a sizing rule.
        out = regime_multiplier(1e6, 1e-6)
        assert out["multiplier"] > 0.0
        assert out["multiplier"] >= MIN_MULTIPLIER

    def test_moderate_spike_stays_inside_bounds_without_clamping(self):
        out = regime_multiplier(0.09, 0.03)   # ratio 3, exponent 1
        assert out["multiplier"] == pytest.approx(1.0 / 3.0)
        assert out["clamped"] is False


class TestExponentIsVisibleAndHonoured:
    def test_default_exponent_is_the_textbook_one(self):
        assert VOL_EXPONENT == 1.0
        assert regime_multiplier(0.06, 0.03)["exponent"] == 1.0

    def test_higher_exponent_shrinks_more(self):
        mild = regime_multiplier(0.06, 0.03, exponent=0.5)["multiplier"]
        strong = regime_multiplier(0.06, 0.03, exponent=1.5)["multiplier"]
        assert strong < mild

    def test_exponent_is_reported_on_every_result(self):
        assert regime_multiplier(0.06, 0.03)["exponent"] == 1.0


class TestUnknownIsNotDefault:
    """The discipline used for PM-3's threshold and the borrow rate."""

    def test_missing_volatility_is_no_op_with_a_stated_reason(self):
        out = regime_multiplier(None, 0.03)
        assert out["multiplier"] == 1.0
        assert out["reason"] == "volatility_unavailable_no_op", (
            "an unusable conditioning variable must SAY it is a no-op, not "
            "silently return 1.0 as though volatility were measured to be "
            "exactly at baseline"
        )

    def test_zero_baseline_is_unknown_not_a_huge_ratio(self):
        assert volatility_ratio(0.03, 0.0) is None
        out = regime_multiplier(0.03, 0.0)
        assert out["multiplier"] == 1.0
        assert out["reason"] == "volatility_unavailable_no_op"

    def test_negative_and_nan_are_unknown(self):
        assert volatility_ratio(-0.03, 0.03) is None
        assert volatility_ratio(float("nan"), 0.03) is None
        assert volatility_ratio(0.03, float("nan")) is None

    def test_junk_is_unknown(self):
        assert volatility_ratio("abc", 0.03) is None

    def test_conditional_risk_is_a_no_op_when_vol_is_unavailable(self):
        # The sizing model must not silently fall back to the fixed
        # fraction in a way that reads as "regime was checked and was
        # normal" — the same distinction the multiplier's `reason` carries.
        out = conditional_risk_percent(0.01, None, 0.03)
        assert out["risk_percent"] == pytest.approx(0.01)
        assert out["reason"] == "volatility_unavailable_no_op"


class TestPerSymbolBaseline:
    """Requirement 2 of the docstring: relative, not absolute."""

    def test_same_absolute_vol_is_unchanged_relative_to_own_baseline(self):
        # BTC at its own 0.03% and DOGE at its own 0.30% are both "normal"
        # for themselves, so both must be no-ops.
        assert regime_multiplier(0.03, 0.03)["multiplier"] == 1.0
        assert regime_multiplier(0.30, 0.30)["multiplier"] == 1.0

    def test_both_symbols_elevated_by_the_same_factor_scale_identically(self):
        # 2x normal on either symbol must give the same multiplier. If
        # this fails, the model is reading symbol identity.
        btc = regime_multiplier(0.06, 0.03)["multiplier"]
        doge = regime_multiplier(0.60, 0.30)["multiplier"]
        assert btc == pytest.approx(doge)


class TestConditionalRiskPercent:
    def test_scales_the_base_fraction(self):
        out = conditional_risk_percent(0.01, 0.06, 0.03)
        assert out["risk_percent"] == pytest.approx(0.01 * 0.5)

    def test_carries_the_full_audit_trail(self):
        # A ledger diff must be able to attribute a P&L change to SIZING
        # rather than to entry selection.
        out = conditional_risk_percent(0.01, 0.06, 0.03)
        for key in ("risk_percent", "base_risk_percent", "multiplier",
                    "ratio", "clamped", "exponent"):
            assert key in out, f"audit trail missing {key}"

    def test_bad_base_risk_is_refused(self):
        assert conditional_risk_percent("abc", 0.03, 0.03)[
            "risk_percent"
        ] is None