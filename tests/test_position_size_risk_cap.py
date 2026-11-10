"""D13 hard per-trade risk cap (ETH swing procedure, 2026-10-24).

AEGIS_MAX_RISK_PER_TRADE clamps the risk fraction inside
PositionSize.calculate -- the ONE place sizing is defined, shared by
backtest and live. Default 0 = disabled = legacy behaviour for every
path that has not exported it. The ETH dev harness registers 0.004
from D12's measured equity walk (0.005 still gives 20.7% DD at a
28-loss streak; 0.004 gives 15.9%).
"""

from decision.risk.position_size import PositionSize


def _qty(risk_percent=0.01):
    return PositionSize().calculate(
        balance=50.0,
        entry=100.0,
        stop_loss=90.0,
        risk_percent=risk_percent,
        leverage=1,
        symbol=None,  # skip lot rounding: measure the risk math itself
    )


def test_default_is_uncapped(monkeypatch):
    monkeypatch.delenv("AEGIS_MAX_RISK_PER_TRADE", raising=False)
    # 50 x 1% = 0.50 risk / 10 stop distance = 0.05 qty
    assert abs(_qty() - 0.05) < 1e-9


def test_cap_clamps_the_risk_fraction(monkeypatch):
    monkeypatch.setenv("AEGIS_MAX_RISK_PER_TRADE", "0.004")
    # 50 x 0.4% = 0.20 risk / 10 = 0.02 qty (capped from 0.01)
    assert abs(_qty() - 0.02) < 1e-9


def test_cap_does_not_raise_risk_below_it(monkeypatch):
    monkeypatch.setenv("AEGIS_MAX_RISK_PER_TRADE", "0.004")
    # 0.2% risk is BELOW the cap: unchanged (min, not a floor)
    assert abs(_qty(risk_percent=0.002) - 0.01) < 1e-9


def test_invalid_env_falls_back_to_legacy(monkeypatch):
    """A typo must disable the cap (legacy sizing), never become 0.0
    -- a silent zero risk would size every trade to nothing, the
    flattering failure mode the cost model already refuses."""
    monkeypatch.setenv("AEGIS_MAX_RISK_PER_TRADE", "banana")
    assert abs(_qty() - 0.05) < 1e-9
