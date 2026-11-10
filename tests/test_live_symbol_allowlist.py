"""Real money trades XRP and DOGE only; the rest keep accruing evidence.

The operator decision of 2026-10-14 was to start live farming on XRPUSD and
DOGEUSD. The code had no way to say that: the scanner rotates over all six
`DEFAULT_SYMBOLS` and the only live switch, `config.exec_policy.LIVE_ALLOWED`,
is global. So "we go live on XRP and DOGE" and "we go live" were the same
statement, and flipping the switch would have armed BTC, ETH, SOL and PAXG
as well.

`config/exec_policy.LIVE_SYMBOL_ALLOWLIST` names the two, and
`execution/risk_gate.check_order` enforces it -- keyed off the live gate, so
it cannot be forgotten by a caller. These tests pin both directions: armed,
it refuses a real order on anything else; disarmed, it must not touch the
demo path that is still collecting evidence on those symbols.
"""

import pytest

from config.constants import DEFAULT_SYMBOLS
from config.exec_policy import (
    LIVE_SYMBOL_ALLOWLIST,
    live_symbol_allowed,
)
from execution.risk_gate import (
    AccountStateProvider,
    OrderRiskRequest,
    RiskGate,
    RiskGateBlocked,
)
from risk.risk_engine import RiskLimits


def _gate(balance=10_000.0):
    state = AccountStateProvider(
        balance=balance,
        peak_equity=balance,
        daily_start_equity=balance,
        current_equity=balance,
    )
    gate = RiskGate(limits=RiskLimits(max_notional=10_000_000))
    gate.state = state
    gate.attach_position_source(lambda: [])
    return gate


def _request(symbol, reduce_only=False):
    return OrderRiskRequest(
        symbol=symbol,
        side="BUY",
        entry=77_900.0,
        stop_loss=77_800.0,
        reduce_only=reduce_only,
    )


def _live(monkeypatch):
    """Arm the live gate the way the operator would, not by patching the guard."""
    import config.exec_policy as policy

    monkeypatch.setattr(policy, "LIVE_ALLOWED", True)
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")


class TestTheAllowlistItself:
    def test_the_universe_is_the_three_the_operator_approved(self):
        """Widened 2026-10-19 on the operator's written instruction."""
        assert tuple(LIVE_SYMBOL_ALLOWLIST) == (
            "XRPUSD", "DOGEUSD", "ETHUSD",
        )

    def test_every_allowlisted_symbol_is_a_real_symbol(self):
        """A typo here is a symbol that can never trade, silently."""
        for symbol in LIVE_SYMBOL_ALLOWLIST:
            assert symbol in DEFAULT_SYMBOLS

    def test_the_allowlist_is_a_subset_so_the_rest_keep_running(self):
        assert set(LIVE_SYMBOL_ALLOWLIST) < set(DEFAULT_SYMBOLS)

    @pytest.mark.parametrize("symbol", ["XRPUSD", "DOGEUSD", "ETHUSD",
                                        "xrpusd", " ethusd "])
    def test_the_three_are_allowed(self, symbol):
        assert live_symbol_allowed(symbol) is True

    @pytest.mark.parametrize("symbol", ["BTCUSD", "SOLUSD", "PAXGUSD",
                                        "XRP", "", None, 7])
    def test_everything_else_is_refused(self, symbol):
        """Including unnormalised forms: fail closed, never guess."""
        assert live_symbol_allowed(symbol) is False


class TestTheGateEnforcesIt:
    def test_a_live_order_on_btcusd_is_refused(self, monkeypatch):
        _live(monkeypatch)
        with pytest.raises(RiskGateBlocked, match="live symbol allowlist"):
            _gate().check_order(_request("BTCUSD"))

    def test_a_live_order_on_the_two_is_sized_as_usual(self, monkeypatch):
        _live(monkeypatch)
        sizing = _gate().check_order(_request("XRPUSD", ))
        assert sizing["symbol"] == "XRPUSD"

    def test_the_demo_path_is_not_touched(self, monkeypatch):
        """LIVE_ALLOWED is False: the other four must keep trading paper.

        The refusal must not appear for ANY reason on this path, because
        these are the symbols still accruing the evidence that decides
        whether they ever get authorised.
        """
        monkeypatch.delenv("AEGIS_EXEC_ENV", raising=False)
        try:
            _gate().check_order(_request("BTCUSD"))
        except RiskGateBlocked as error:
            assert "live symbol allowlist" not in str(error), (
                "the live universe guard fired on the demo path"
            )

    def test_a_live_close_on_a_non_allowlisted_symbol_is_not_blocked(
        self, monkeypatch
    ):
        """Stranding an open position is worse than closing it."""
        _live(monkeypatch)
        try:
            _gate().check_order(_request("BTCUSD", reduce_only=True))
        except RiskGateBlocked as error:
            assert "live symbol allowlist" not in str(error)

    def test_the_guard_arms_itself_when_live_opens(self, monkeypatch):
        """No caller has to pass the allowlist for it to take effect."""
        import config.exec_policy as policy

        assert live_symbol_allowed("BTCUSD") is False
        monkeypatch.setattr(policy, "LIVE_ALLOWED", True)
        monkeypatch.setenv("AEGIS_EXEC_ENV", "live")
        with pytest.raises(RiskGateBlocked):
            _gate().check_order(_request("SOLUSD"))
