"""
Live bracket-attach probe (Phase 12 prep, demo funds only).

Discovers, against the real testnet, how Delta's bracket API attaches
to an open position: opens a tiny 1-lot market position, reads the
position back, tries bracket schema variants, records which one the
exchange accepts (saved to backtest_output or data/execution), then
flattens with a reduce-only market close.

Usage (demo keys in .env required):

    AEGIS_EXEC_ARMED=1 python -m tools.probe_bracket_flow --symbol BTCUSD
"""

import argparse
import json
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

from core.paths import DATA_DIR, PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from exchange.endpoints import POSITIONS_MARGINED
from execution.config import TESTNET_BASE_URL, resolve_environment
from execution.order_manager import (
    ExecutionError,
    OrderManager,
    OrderRejected,
    new_client_order_id,
)
from execution.live_state import _position_side
from execution.safety import ExecutionSafety


def _reference_price(symbol):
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


def _read_position(client, symbol):
    # Every position in ONE call, on the endpoint the venue
    # answers. This probe used the bare `/v2/positions`, which
    # Delta refuses with `400 bad_schema` (2026-10-16), so a
    # failing read looked like a flat account and the probe
    # reported a bracket attaching to nothing.
    payload = client.get(POSITIONS_MARGINED) or {}
    rows = payload.get("result") or []
    if isinstance(rows, dict):
        rows = [rows]
    for row in rows:
        if str(
            row.get("product_symbol") or row.get("symbol") or ""
        ).upper() == symbol.upper():
            raw_size = float(row.get("size") or 0)
            size = abs(raw_size)
            if size > 0:
                return {
                    "size": size,
                    # The sign, not the row's `side`: this probe is what
                    # recorded "no side" for three longs on 2026-10-16,
                    # and a position record without a direction is how a
                    # close gets computed the wrong way later.
                    "side": _position_side(row, raw_size),
                    "entry_price": row.get("entry_price"),
                    "product_id": row.get("product_id"),
                    "raw_keys": sorted(row.keys()),
                }
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSD")
    args = parser.parse_args()

    print(
        f"=== bracket-attach probe - {datetime.now(timezone.utc):%H:%M:%S} UTC ==="
    )
    environment = resolve_environment("testnet")
    safety = ExecutionSafety(component="bracket-probe")
    safety.arm("bracket-attach probe (demo funds)")
    manager = OrderManager(safety, env="testnet")
    from execution.risk_gate import RiskGate

    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    manager.attach_risk_gate(gate)
    client = manager.client
    # This probe places real testnet orders. Without a position source
    # the gate's aggregate caps read an account it believes is flat.
    from execution.live_state import open_positions_reader

    gate.attach_position_source(open_positions_reader(client))

    reference = _reference_price(args.symbol)
    # TP/SL must sit on the instrument's tick grid, or the venue refuses
    # the whole bracket with "is not a multiple of tick size" (measured
    # 2026-10-17 on this probe's sibling, the rehearsal).
    from config.instruments import get_spec

    tick = get_spec(args.symbol).tick_size

    def at_tick(value):
        return round(round(value / tick) * tick, 8)

    take_profit = at_tick(reference * 1.01)
    stop_loss = at_tick(reference * 0.99)
    print(f"reference={reference} tick={tick} "
          f"tp={take_profit} sl={stop_loss}")

    # 1. Market entry: 1 lot
    entry = manager.place_market_order(
        args.symbol,
        "BUY",
        1,
        entry=reference,
        stop_loss=reference * 0.95,
        context={"probe": "bracket_attach_entry"},
    )
    print(f"entry order: {entry.get('order_id')} state={entry.get('state')}")
    import time

    time.sleep(3)

    position = _read_position(client, args.symbol)
    print(f"position after entry: {position}")
    if position is None:
        print("ABORT: no position opened; nothing to bracket or close.")
        return 2

    # 2. Bracket variants against the open position
    variants = [
        # (label, body-overrides)
        (
            "flat-take_profit/stop_loss dicts",
            {
                "take_profit": {
                    "order_type": "limit_order",
                    "limit_price": f"{take_profit}",
                },
                "stop_loss": {
                    "order_type": "stop_market_order",
                    "stop_price": f"{stop_loss}",
                },
            },
        ),
        (
            "legs carrying product_id",
            {
                "take_profit": {
                    "order_type": "limit_order",
                    "limit_price": f"{take_profit}",
                    "product_id": manager._product_id(args.symbol),
                },
                "stop_loss": {
                    "order_type": "stop_market_order",
                    "stop_price": f"{stop_loss}",
                    "product_id": manager._product_id(args.symbol),
                },
            },
        ),
        (
            "with bracket_response_type",
            {
                "bracket_response_type": "single_order_with_tpsl",
                "take_profit": {
                    "order_type": "limit_order",
                    "limit_price": f"{take_profit}",
                },
                "stop_loss": {
                    "order_type": "stop_market_order",
                    "stop_price": f"{stop_loss}",
                },
            },
        ),
    ]

    results = []
    working = None
    for label, overrides in variants:
        body = {
            "product_id": manager._product_id(args.symbol),
            "size": 1,
            "side": "sell",
            "order_type": "limit_order",
            "limit_price": f"{reference * 0.5:.1f}",  # unfillable exit leg
            "client_order_id": new_client_order_id(prefix="AEGIS-BR"),
        }
        body.update(overrides)
        try:
            response = client.post("/v2/orders/bracket", body=body)
            print(f"[SCHEMA-OK] {label}: {json.dumps(response)[:200]}")
            results.append((label, "OK", response))
            working = (label, body)
            break
        except RuntimeError as error:
            print(f"[SCHEMA-NO] {label}: {str(error)[:220]}")
            results.append((label, "NO", str(error)[:300]))

    record = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "symbol": args.symbol,
        "position_used": position,
        "working_schema": working[0] if working else None,
        "working_body": working[1] if working else None,
        "variants": results,
    }
    out = DATA_DIR / "execution" / "bracket_schema_probe.json"
    out.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"recorded: {out}")

    # 3. Flatten: cancel resting, reduce-only market close
    try:
        client._request(
            "DELETE",
            "/v2/orders/all",
            body={"product_id": manager._product_id(args.symbol)},
        )
        print("resting orders cancelled (cancel-all)")
    except RuntimeError as error:
        print(f"cancel-all note: {str(error)[:120]}")
    try:
        closed = manager.close_position_market(args.symbol)
        print(
            f"flatten: order_id={closed.get('order_id')} "
            f"state={closed.get('state')}"
        )
    except (ExecutionError, OrderRejected) as error:
        print(f"flatten note: {error}")
    final_position = _read_position(client, args.symbol)
    print(f"final position: {final_position}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
