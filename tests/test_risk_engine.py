"""Tests for the Step 5 risk engine (docs/REAL_MONEY_READINESS.md)."""

import pytest

from config.instruments import get_spec
from risk.risk_engine import (
    AccountState,
    RiskLimits,
    RiskViolation,
    calculate_position_size,
    check_consecutive_loss_limit,
    check_correlation_exposure,
    check_daily_drawdown_limit,
    enforce_risk_limits,
)


LOT = float(get_spec("BTCUSD").lot_size)


def test_position_size_uses_whole_lots_and_risk_budget():
    # $100 risk, 3000-point stop, 0.001 lot -> 33 lots = 0.033 BTC
    result = calculate_position_size(10_000, 0.01, 77_900, 74_900, "BTCUSD")
    assert result["lots"] == 33
    assert abs(result["quantity"] - 33 * LOT) < 1e-12
    assert result["risk_amount"] == pytest.approx(100.0)
    assert result["stop_distance"] == 3_000.0


def test_position_size_rejects_when_risk_cannot_fund_one_lot():
    # $0.05 risk at a 100-point stop needs 0.0005 BTC — under one 0.001 lot.
    with pytest.raises(RiskViolation):
        calculate_position_size(10_000, 0.000005, 77_900, 77_800)


def test_position_size_rejects_bad_inputs():
    with pytest.raises(RiskViolation):
        calculate_position_size(0, 0.01, 100, 90)
    with pytest.raises(RiskViolation):
        calculate_position_size(10_000, 0.10, 100, 90)  # > 5% refused outright
    with pytest.raises(RiskViolation):
        calculate_position_size(10_000, 0.01, 100, 100)  # zero stop distance
    with pytest.raises(RiskViolation):
        calculate_position_size(10_000, 0.01, -100, 90)


def test_drawdown_limit_boundaries():
    # exactly at 5% -> still allowed; a hair beyond -> blocked
    assert check_daily_drawdown_limit(95_000, 100_000, 0.05) is True
    assert check_daily_drawdown_limit(94_999.99, 100_000, 0.05) is False
    # new equity high resets the reference
    assert check_daily_drawdown_limit(101_000, 100_000, 0.05) is True
    # no peak yet -> allowed
    assert check_daily_drawdown_limit(50.0, 0, 0.05) is True


def test_consecutive_loss_limit_boundaries():
    assert check_consecutive_loss_limit(4, 5) is True
    assert check_consecutive_loss_limit(5, 5) is False
    assert check_consecutive_loss_limit(6, 5) is False


def test_correlation_cluster_blocks_second_major():
    assert check_correlation_exposure([], "BTCUSD") is True
    assert check_correlation_exposure([{"symbol": "BTCUSD"}], "ETHUSD") is False
    assert check_correlation_exposure([{"symbol": "ETHUSD"}], "ETHUSD") is False
    # a non-cluster symbol is never correlated with the majors here
    assert check_correlation_exposure([{"symbol": "BTCUSD"}], "SOLUSD") is True


def test_enforce_passes_clean_candidate():
    state = AccountState(
        balance=10_000, peak_equity=10_000, daily_start_equity=10_000,
        current_equity=10_000, consecutive_losses=0, open_positions=[],
    )
    candidate = {
        "symbol": "BTCUSD", "risk_per_trade_pct": 0.01,
        "leverage": 1.0, "notional": 78.0,
    }
    assert enforce_risk_limits(candidate, state) is True


def _state(**overrides):
    base = dict(
        balance=10_000, peak_equity=10_000, daily_start_equity=10_000,
        current_equity=10_000, consecutive_losses=0, open_positions=[],
    )
    base.update(overrides)
    return AccountState(**base)


CANDIDATE = {
    "symbol": "BTCUSD", "risk_per_trade_pct": 0.01,
    "leverage": 1.0, "notional": 78.0,
}


def test_enforce_rejects_each_gate_by_name():
    # drawdown breached (peak 100k -> equity 94k = 6%)
    with pytest.raises(RiskViolation, match="daily_drawdown"):
        enforce_risk_limits(
            dict(CANDIDATE),
            _state(peak_equity=100_000, current_equity=94_000),
        )
    # loss streak at halt
    with pytest.raises(RiskViolation, match="consecutive_losses"):
        enforce_risk_limits(
            dict(CANDIDATE), _state(consecutive_losses=5)
        )
    # correlated exposure (any open major blocks the new BTC candidate;
    # position cap raised here so correlation is the gate that fires)
    with pytest.raises(RiskViolation, match="correlation_exposure"):
        enforce_risk_limits(
            dict(CANDIDATE),
            _state(
                open_positions=[{"symbol": "ETHUSD", "notional": 10.0}]
            ),
            RiskLimits(max_open_positions=2),
        )
    # per-trade risk over the cap
    with pytest.raises(RiskViolation, match="max_risk_per_trade"):
        enforce_risk_limits(
            {**CANDIDATE, "risk_per_trade_pct": 0.03}, _state()
        )
    # leverage cap — the CAP is pinned explicitly, not via the
    # default: the shipped default is 100.0 as of the operator
    # instruction 2026-10-18 (docs/LEVERAGE_DEVIATION_100X_2026_10_18),
    # so a test that relied on the default would silently stop testing
    # the refusal at all.
    with pytest.raises(RiskViolation, match="max_leverage"):
        enforce_risk_limits(
            {**CANDIDATE, "leverage": 5.0}, _state(),
            RiskLimits(max_leverage=1.0),
        )
    # and the shipped default is exactly the operator-signed ceiling
    assert RiskLimits().max_leverage == 100.0
    with pytest.raises(RiskViolation, match="max_leverage"):
        enforce_risk_limits(
            {**CANDIDATE, "leverage": 100.1}, _state())
    # notional cap (78 + 200 > 250; count cap raised so notional fires)
    with pytest.raises(RiskViolation, match="max_notional"):
        enforce_risk_limits(
            dict(CANDIDATE),
            _state(open_positions=[{"symbol": "SOLUSD", "notional": 200.0}]),
            RiskLimits(max_open_positions=2),
        )
    # position count cap
    with pytest.raises(RiskViolation, match="max_open_positions"):
        enforce_risk_limits(
            dict(CANDIDATE),
            _state(open_positions=[{"symbol": "SOLUSD", "notional": 5.0}]),
        )


class TestReduceOnlyIsNotStranded:
    """A close cannot grow exposure, so the growth caps must not refuse
    it. Measured 2026-10-16: the demo account's three stale legs against
    max_open_positions=1 / max_notional=250 refused every close."""

    BOOK = [
        {"symbol": "ETHUSD", "side": "BUY", "quantity": 1.0,
         "notional": 2_672.25, "in_cluster": True},
        {"symbol": "XRPUSD", "side": "BUY", "quantity": 1.0,
         "notional": 1.409, "in_cluster": False},
        {"symbol": "PAXGUSD", "side": "BUY", "quantity": 1.0,
         "notional": 4_144.33, "in_cluster": False},
    ]
    CLOSE = {
        "symbol": "ETHUSD", "risk_per_trade_pct": 0.0,
        "leverage": 1.0, "notional": 26.72,
    }

    def test_the_growth_caps_refuse_it_when_they_are_applied(self):
        """The defect, asserted so the exemption below is understood:
        with the growth checks on, this close is refused."""
        with pytest.raises(
            RiskViolation,
            match="correlation_exposure|max_open_positions|max_notional",
        ):
            enforce_risk_limits(
                dict(self.CLOSE), _state(open_positions=list(self.BOOK))
            )

    def test_reduce_only_skips_the_growth_caps(self):
        assert enforce_risk_limits(
            dict(self.CLOSE),
            _state(open_positions=list(self.BOOK)),
            reduce_only=True,
        ) is True
        # Every leg, not only the one that failed on correlation.
        for symbol in ("XRPUSD", "PAXGUSD"):
            assert enforce_risk_limits(
                {**self.CLOSE, "symbol": symbol},
                _state(open_positions=list(self.BOOK)),
                reduce_only=True,
            ) is True

    def test_reduce_only_still_obeys_the_halt_guards(self):
        """The exemption is narrow: a halted account refuses the close
        too, so this is not "reduce-only skips the gate"."""
        with pytest.raises(RiskViolation, match="consecutive_losses"):
            enforce_risk_limits(
                dict(self.CLOSE),
                _state(consecutive_losses=5, open_positions=list(self.BOOK)),
                reduce_only=True,
            )
        with pytest.raises(RiskViolation, match="daily_drawdown"):
            enforce_risk_limits(
                dict(self.CLOSE),
                _state(peak_equity=10_000, current_equity=9_400,
                       open_positions=list(self.BOOK)),
                reduce_only=True,
            )

    def test_the_growth_caps_still_bind_an_open(self):
        """Positive control: on the same book an OPENING candidate is
        still refused, so the exemption is the close and not a hole.

        Both firing gates are asserted because they are checked in
        order: a BTCUSD open trips on the cluster first, and only a
        candidate outside the cluster reaches the count cap."""
        with pytest.raises(RiskViolation, match="correlation_exposure"):
            enforce_risk_limits(
                CANDIDATE, _state(open_positions=list(self.BOOK))
            )
        with pytest.raises(RiskViolation, match="max_open_positions"):
            enforce_risk_limits(
                {**CANDIDATE, "symbol": "XRPUSD"},
                _state(open_positions=list(self.BOOK)),
            )


def test_limits_defaults_match_readiness_doc():
    limits = RiskLimits()
    assert limits.max_risk_per_trade == pytest.approx(0.02)
    assert limits.max_daily_drawdown == pytest.approx(0.05)
    assert limits.max_consecutive_losses == 5
