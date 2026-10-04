"""The aggregate risk caps, proven to actually run.

Three gates read `AccountState.open_positions`: `max_notional`,
`max_open_positions` and `correlation_exposure`. Until now all three
read a list that production never filled, so an account holding $2,200
of open notional passed a $250 cap -- every order sized against an
empty account.

`RiskGate.load_state_from_balance` builds its state with
`open_positions=[]`, and `live_state.refresh_state` populated a
separate `AccountStateProvider` the gate never read. Nothing connected
them, and `refresh_state` had no production caller at all.

These tests drive the real `check_order` and assert on the gate's own
reason string, so they fail if a cap stops holding rather than merely
if a number moved.
"""

from dataclasses import replace

import pytest

from execution.risk_gate import (
    OrderRiskRequest,
    RiskGate,
    RiskLimits,
    build_state_from_balance,
)


# XRPUSD: lot_size 1.0, so `lots` maps directly to contracts and
# entry*lots is exact notional. SOLUSD is outside the BTC/ETH
# correlation cluster, so correlation cannot mask the notional result.
XRP = {"symbol": "XRPUSD", "entry": 2.0, "stop": 1.9}


def _open(position_notional, symbol="SOLUSD"):
    return [
        {
            "symbol": symbol,
            "side": "BUY",
            "quantity": position_notional,
            "notional": position_notional,
            "leverage": 1.0,
        }
    ]


def _gate(open_positions=(), limits=None, balance=10_000.0):
    """A gate wired the way demo_trading_service wires one."""
    limits = limits or replace(RiskLimits(), max_open_positions=99)
    gate = RiskGate(limits=limits)
    gate.load_state_from_balance(lambda: balance)
    if open_positions is not None:
        gate.attach_position_source(lambda: _open(open_positions[0])
                                    if open_positions else [])
    return gate


def _request(lots, symbol=None, entry=None, stop=None, **kw):
    return OrderRiskRequest(
        symbol=symbol or XRP["symbol"],
        side="BUY",
        lots=lots,
        entry=entry or XRP["entry"],
        stop_loss=stop or XRP["stop"],
        **kw,
    )


class TestTheCapHolds:
    def test_an_aggregate_over_the_cap_is_refused(self):
        """THE defect. $200 already open plus $200 more is $400 against
        a $250 cap. Before the fix this was accepted, because the gate
        believed the account held nothing."""
        gate = _gate(open_positions=(200.0,))
        with pytest.raises(Exception) as caught:
            gate.check_order(_request(lots=100))
        assert "max_notional" in str(caught.value), (
            f"refused for the wrong reason ({caught.value}); the "
            f"aggregate cap is not what stopped this order"
        )

    def test_the_same_order_is_allowed_when_nothing_is_open(self):
        """The control. Without it, a test that simply refused
        everything would also pass."""
        gate = _gate(open_positions=())
        result = gate.check_order(_request(lots=100))
        assert result["notional"] > 0

    def test_an_aggregate_under_the_cap_is_allowed(self):
        gate = _gate(open_positions=(100.0,))
        result = gate.check_order(_request(lots=50))  # 100 + 100 = 200
        assert result["notional"] > 0

    def test_the_cap_is_enforced_per_order_not_just_at_boot(self):
        """A position opened AFTER the gate was armed must still count.
        Reading positions once at construction would pass the test
        above and fail this one."""
        live = {"notional": []}

        gate = RiskGate(limits=replace(RiskLimits(), max_open_positions=99))
        gate.load_state_from_balance(lambda: 10_000.0)
        gate.attach_position_source(
            lambda: [{"symbol": "SOLUSD", "side": "BUY",
                      "quantity": 10.0, "notional": live["notional"][0]}]
            if live["notional"] else []
        )

        gate.check_order(_request(lots=100))  # nothing open: fine
        live["notional"].append(200.0)         # venue now holds $200
        with pytest.raises(Exception, match="max_notional"):
            gate.check_order(_request(lots=100))


class TestEveryOrderPathIsCovered:
    def test_all_three_place_methods_call_the_gate(self):
        """The four entry points. `close_position_market` delegates to
        `place_market_order`, so three are the whole surface; a new
        order method that skips check_order would be the way this
        protection is lost again."""
        import inspect

        from execution.order_manager import OrderManager

        for name in ("place_limit_order", "place_market_order",
                     "place_bracket_order"):
            source = inspect.getsource(getattr(OrderManager, name))
            assert "self.risk_gate.check_order(" in source, (
                f"{name} submits without the risk gate; the aggregate "
                f"caps do not apply to it"
            )
        # And the close path routes through the gated market method.
        close = inspect.getsource(OrderManager.close_position_market)
        assert "self.place_market_order(" in close

    def test_the_gate_property_refuses_to_be_absent(self):
        """Fail-closed: no gate means no orders, not unguarded orders."""
        from execution.order_manager import ExecutionError, OrderManager

        manager = OrderManager.__new__(OrderManager)
        manager._risk_gate = None
        with pytest.raises(ExecutionError, match="no risk gate attached"):
            _ = manager.risk_gate


class TestFailsClosedOnBadReads:
    def test_a_raising_source_keeps_the_last_known_positions(self):
        """A transient exchange error must not reopen the cap by
        making the account look flat."""
        gate = _gate(open_positions=(200.0,))
        assert gate.refresh_positions() is True
        assert len(gate.state.open_positions) == 1

        def boom():
            raise RuntimeError("exchange unreachable")

        gate.attach_position_source(boom)
        assert gate.refresh_positions() is False
        with pytest.raises(Exception, match="max_notional"):
            gate.check_order(_request(lots=100))

    def test_a_none_source_is_treated_as_no_data_not_as_flat(self):
        gate = _gate(open_positions=(200.0,))
        assert gate.refresh_positions() is True   # $200 is now known
        assert len(gate.state.open_positions) == 1
        gate.attach_position_source(lambda: None)
        assert gate.refresh_positions() is False
        assert len(gate.state.open_positions) == 1, (
            "a source returning None was treated as a flat account, "
            "which reopens the cap it exists to hold"
        )

    def test_a_gate_with_no_source_refuses_to_size(self):
        """A gate with no position source must REFUSE an opening order.

        It is the state in which every aggregate cap is vacuous, so it
        is indistinguishable from having no caps at all. Only reduce-only
        is exempt -- see the next test.
        """
        gate = RiskGate(limits=replace(RiskLimits(), max_open_positions=99))
        gate.load_state_from_balance(lambda: 10_000.0)
        assert gate.refresh_positions() is False
        with pytest.raises(Exception, match="no position source attached"):
            gate.check_order(_request(lots=1))

    def test_the_offline_escape_hatch_still_allows_sizing(self):
        """A caller that cannot reach a venue -- backtest, replay, a
        sizing unit test -- declares that in words, which is greppable
        and auditable, rather than passing a bare flag."""
        gate = RiskGate(
            limits=replace(RiskLimits(), max_open_positions=99),
            unverified_exposure_reason="backtest: no venue",
        )
        gate.load_state_from_balance(lambda: 10_000.0)
        assert gate.check_order(_request(lots=1))["notional"] > 0

    def test_a_reduce_only_close_is_never_refused(self):
        """A close shrinks exposure. Refusing it would strand a position
        exactly when the system is least able to reduce it."""
        gate = RiskGate(limits=replace(RiskLimits(), max_open_positions=99))
        gate.load_state_from_balance(lambda: 10_000.0)
        from execution.risk_gate import OrderRiskRequest

        close = OrderRiskRequest(
            symbol=XRP["symbol"], side="SELL", lots=1,
            entry=XRP["entry"], stop_loss=XRP["stop"], reduce_only=True,
        )
        assert gate.check_order(close)["reduce_only"] is True

    def test_refresh_before_state_is_a_no_op_not_a_crash(self):
        gate = RiskGate(limits=replace(RiskLimits(), max_open_positions=99))
        assert gate.refresh_positions() is False


class TestBuildStateIsNotTheWholeTruth:
    def test_it_still_starts_empty(self):
        """Documented behaviour, asserted so the fix is understood: the
        loader is a starting point, and attach_position_source is what
        makes it current."""
        state = build_state_from_balance(lambda: 10_000.0)
        assert state.open_positions == []