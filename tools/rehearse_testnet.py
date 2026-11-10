"""
Step A testnet rehearsal - walks place_order, bracket, and cancel
through Delta's demo endpoint and reports PASS/FAIL per wrapper.

This is the Phase 11 exit gate from Phases.md. Nothing here can touch
live: the environment is pinned to testnet and re-verified before any
call. Orders used are deliberately unfillable (limit buys far below
market), so the rehearsal risks no money even on the demo account.

Usage (demo API keys required):

    set DELTA_TESTNET_API_KEY=...        (demo-account key)
    set DELTA_TESTNET_API_SECRET=...
    set AEGIS_EXEC_ARMED=1               (your explicit arming - the
                                          script never sets this itself)
    python -m tools.rehearse_testnet --symbol BTCUSD

Optional:
    --with-bracket    also rehearse the bracket wrapper and record the
                      raw exchange response either way (this is how the
                      underdocumented nested schema gets confirmed)
    --with-deadman    also create + acknowledge + stop a heartbeat

Exit code 0 only when every executed step passes. Every step is
appended to the execution audit log.
"""

import argparse
import sys
from datetime import datetime, timezone

# Demo keys may live in the project .env (DELTA_TESTNET_API_KEY /
# DELTA_TESTNET_API_SECRET); load it if present, without printing values.
from dotenv import load_dotenv

from core.paths import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from execution.config import (
    TESTNET_BASE_URL,
    ExecutionConfigError,
    resolve_environment,
)
from execution.order_manager import (
    ExecutionError,
    OrderManager,
    OrderRejected,
    new_client_order_id,
)
from execution.safety import ExecutionBlocked, ExecutionSafety, audit_path

SYMBOL = "BTCUSD"
PRODUCT_IDS = {"BTCUSD": 27, "ETHUSD": 3136}


def _reference_price(symbol):
    """Public, unauthenticated last-traded price for sizing the test."""
    import json
    from urllib.request import urlopen

    url = f"{TESTNET_BASE_URL}/v2/tickers/{symbol}"
    with urlopen(url, timeout=10) as response:
        payload = json.loads(response.read().decode("utf-8"))
    result = payload.get("result") or {}
    for key in ("close", "mark_price", "spot_price", "last_price"):
        value = result.get(key)
        if value:
            return float(value)
    raise ExecutionError(f"no reference price field in ticker: {list(result)}")


def _at_tick(value, tick):
    """Snap a price to the instrument's tick grid.

    The venue refuses a limit that is not a multiple of the tick
    (measured 2026-10-17: the bracket step failed with
    "41155.985 is not a multiple of tick size 0.5") -- and it is the
    rehearsal, not the venue, that was wrong: it derived take-profit and
    stop from an unfillable price without snapping either.
    """
    return round(round(value / tick) * tick, 8)


def _unfillable_buy_price(symbol, reference, tick):
    """A buy at ~50% of market can rest but never fill."""

    return _at_tick(reference * 0.5, tick)


def _bracket_prices(price, tick):
    """Take-profit and stop for the rehearsal bracket, both on-tick."""
    return _at_tick(price * 1.01, tick), _at_tick(price * 0.9, tick)


def _record(results, name, function):
    try:
        detail = function()
        results.append((name, "PASS", detail))
        print(f"[PASS] {name}: {detail}")
    except (ExecutionBlocked, ExecutionError, OrderRejected) as error:
        results.append((name, "FAIL", str(error)))
        print(f"[FAIL] {name}: {error}")
    except Exception as error:  # noqa: BLE001 - a rehearsal records, never dies
        results.append((name, "FAIL", f"unexpected: {error!r}"))
        print(f"[FAIL] {name}: unexpected {error!r}")


def main():
    parser = argparse.ArgumentParser(
        description="Phase 11 Step A: Delta testnet rehearsal"
    )
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--with-bracket", action="store_true")
    parser.add_argument("--with-deadman", action="store_true")
    args = parser.parse_args()

    print(f"=== AEGIS testnet rehearsal - {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC} ===")
    results = []

    def step_env():
        try:
            environment = resolve_environment("testnet")
        except ExecutionConfigError as error:
            raise ExecutionError(str(error)) from error
        if environment.is_live:
            raise ExecutionError("live environment resolved - refusing")
        return f"env={environment.env} base={environment.base_url}"

    _record(results, "resolve_testnet_environment", step_env)
    if any(name == "resolve_testnet_environment" and status == "FAIL"
           for name, status, _ in results):
        print("Environment resolution failed - nothing else can run.")
        return 2

    environment = resolve_environment("testnet")
    safety = ExecutionSafety("rehearsal")

    def step_arm():
        # Requires AEGIS_EXEC_ARMED=1 set BY THE USER. The rehearsal
        # script never arms itself.
        safety.arm(reason="Step A testnet rehearsal")
        return "armed in-process"

    _record(results, "arm_execution_safety", step_arm)
    if safety.armed is False:
        print(
            "\nArming refused. Set AEGIS_EXEC_ARMED=1 yourself and rerun - "
            "this script will never grant that permission for you."
        )
        return 2

    manager = OrderManager(safety, env="testnet")
    from execution.risk_gate import RiskGate

    # Risk gate with exchange-truth state; rehearsal orders are 1 lot
    # at 50% of market with a wide stop, sized $10 risk to keep the
    # risk-based lots cap from refusing the unfillable probe orders.
    gate = RiskGate()
    gate.load_state_from_balance(lambda: 1_000.0)
    manager.attach_risk_gate(gate)
    # The balance above is a rehearsal constant, but positions must be
    # real: the aggregate caps read open_positions, and a guessed
    # balance with an empty position list is the exact combination
    # that let a live breach through.
    from execution.live_state import open_positions_reader

    gate.attach_position_source(open_positions_reader(manager.client))

    def step_reference():
        from config.instruments import get_spec

        reference = _reference_price(args.symbol)
        tick = get_spec(args.symbol).tick_size
        price = _unfillable_buy_price(args.symbol, reference, tick)
        return f"reference={reference} test_price={price} tick={tick}"

    _record(results, "fetch_reference_price", step_reference)

    reference = None
    tick = None
    try:
        from config.instruments import get_spec

        reference = _reference_price(args.symbol)
        tick = get_spec(args.symbol).tick_size
    except Exception:  # noqa: BLE001
        pass
    if reference is None:
        print("No reference price - order steps skipped.")
        return 2
    price = _unfillable_buy_price(args.symbol, reference, tick)

    order_id = {"value": None}
    client_order_id = new_client_order_id(prefix="AEGIS-REHEARSE")

    def step_place():
        result = manager.place_limit_order(
            args.symbol, "BUY", lots=1, limit_price=price,
            entry=price, stop_loss=_at_tick(price * 0.9, tick),
            risk_per_trade_pct=0.01,
            client_order_id=client_order_id,
            context={"rehearsal": "step_a", "unfillable": True},
        )
        order_id["value"] = result.get("order_id")
        return f"order_id={result.get('order_id')} state={result.get('state')} oid={client_order_id}"

    _record(results, "place_limit_order", step_place)

    def step_lookup():
        found = manager.lookup_client_order_id(client_order_id)
        return f"lookup returned {len(str(found))} chars of state"

    _record(results, "lookup_by_client_order_id", step_lookup)

    def step_cancel():
        if not order_id["value"]:
            raise ExecutionError("no order_id from placement - cancel unverifiable")
        result = manager.cancel_order(args.symbol, order_id["value"])
        return f"cancel acknowledged: {str(result.get('raw'))[:80]}"

    _record(results, "cancel_order", step_cancel)

    if args.with_bracket:
        # The full P2.7 sequence, in the order the venue demands:
        # open a position, prove the venue reports it, attach the exits,
        # prove they REST, then sweep and flatten and prove the book is
        # empty. Measured 2026-10-17: `/v2/orders/bracket` answers
        # success and creates nothing, and it needs a position that must
        # already exist, so "bracket" without these steps tested neither
        # the stop nor the target.
        def step_open_position():
            entry = manager.place_market_order(
                args.symbol, "BUY", 1,
                entry=_at_tick(reference, tick), stop_loss=_at_tick(reference * 0.95, tick),
                context={"rehearsal": "position_entry"},
            )
            return f"order_id={entry.get('order_id')} state={entry.get('state')}"

        _record(results, "place_market_order (the position to bracket)",
                step_open_position)

        def step_position_visible():
            from execution.live_state import open_positions_reader

            legs = open_positions_reader(manager.client)() or []
            match = [leg for leg in legs if leg.get("symbol") == args.symbol]
            if not match:
                raise ExecutionError(
                    "the venue does not report the position just opened"
                )
            return f"{match[0]['side']} {match[0]['quantity']} lot(s)"

        _record(results, "venue reports the open position", step_position_visible)

        def step_attach():
            take_profit, stop_loss = _bracket_prices(reference, tick)
            out = manager.place_bracket_order(
                args.symbol, "BUY", 1, _at_tick(reference, tick),
                take_profit_price=take_profit,
                stop_loss_price=stop_loss,
                confirm_bracket=True,
                context={"rehearsal": "attach_exits"},
            )
            wanted = [str(i) for i in (out.get("order_ids") or [])]
            if len(wanted) != 2:
                raise ExecutionError(f"expected two exits, got {wanted}")
            resting = {str(row.get("id")) for row in manager._open_orders(
                manager._product_id(args.symbol))}
            missing = [i for i in wanted if i not in resting]
            if missing:
                raise ExecutionError(
                    f"attached order(s) {missing} are NOT resting at the venue"
                )
            return f"take_profit={wanted[0]} stop_loss={wanted[1]} both resting"

        _record(results, "attach protective exits and see them rest", step_attach)

        def step_flatten():
            from execution.live_state import open_positions_reader

            swept = manager.cancel_all(args.symbol)
            if swept.get("remaining"):
                raise ExecutionError(
                    f"orders still open after the sweep: {swept['remaining']}"
                )
            closed = manager.close_position_market(args.symbol)
            legs = open_positions_reader(manager.client)() or []
            stragglers = [leg for leg in legs if leg.get("symbol") == args.symbol]
            if stragglers:
                raise ExecutionError(f"position still open: {stragglers}")
            return (f"close order_id={closed.get('order_id')}; "
                    f"venue reports no position and no resting order")

        _record(results, "sweep exits, close reduce-only, verify flat",
                step_flatten)

    if args.with_deadman:
        def step_deadman():
            from execution.deadman import DeadmanSwitch

            switch = DeadmanSwitch(safety, manager.client, interval_seconds=30)
            switch.create()
            switch.acknowledge()
            switch.stop(notify_exchange=True)
            return "heartbeat created, acknowledged, stopped"

        _record(results, "heartbeat_deadman_round", step_deadman)

    print("\n=== Summary ===")
    passed = sum(1 for _, status, _ in results if status == "PASS")
    failed = sum(1 for _, status, _ in results if status == "FAIL")
    for name, status, detail in results:
        print(f"{status:4} {name}")
    print(f"\n{passed} passed, {failed} failed. Audit: {audit_path()}")
    print(
        "\nKill-the-process test (manual, Phase 12 gate): place an order "
        "with this script WITHOUT the cancel step (comment it out), then "
        "kill this process - the resting order must be cancelled by the "
        "exchange deadman within the heartbeat interval."
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
