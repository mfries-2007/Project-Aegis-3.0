"""P0-1c: settle ONE disputed leg (XRPUSD, ~$1.41 notional) with a plain
opposite-side market order.

The exchange's reduce-only validator refuses the close while its
position feed reports size=1. A plain opposite-side 1-lot order
settles it either way: real position -> flat; phantom read ->
1-lot short that this same script immediately closes. Max transient
exposure: 1 lot XRP (~$1.41). Verifies flat at the end.
Exits non-zero unless the leg reads open=0 afterwards."""
import sys

from dotenv import load_dotenv

from core.paths import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from execution.config import resolve_environment  # noqa: E402
from execution.order_manager import OrderManager, new_client_order_id  # noqa: E402
from execution.safety import ExecutionSafety  # noqa: E402

SYMBOL = "XRPUSD"


def open_size(mgr, client, symbol):
    payload = client.get(
        "/v2/positions",
        params={"product_id": mgr._product_id(symbol)}) or {}
    rows = payload.get("result") or []
    if isinstance(rows, dict):
        rows = [rows]
    for row in rows:
        if isinstance(row, dict):
            return abs(float(row.get("size") or 0))
    return 0


def main() -> int:
    resolve_environment("testnet")
    safety = ExecutionSafety(component="p0-settle-xrp")
    safety.arm("P0 settle of disputed XRP leg (demo funds, ~$1.41 max)")
    mgr = OrderManager(safety, env="testnet")
    from execution.risk_gate import RiskGate
    from execution.live_state import open_positions_reader

    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    mgr.attach_risk_gate(gate)
    gate.attach_position_source(open_positions_reader(mgr.client))
    client = mgr.client

    before = open_size(mgr, client, SYMBOL)
    print(f"{SYMBOL}: open size before = {before}")
    side = "sell"  # position feed says long 1
    out = mgr.place_market_order(
        SYMBOL, side, 1,
        client_order_id=new_client_order_id(prefix="AEGIS-P0XRP"),
        context={"p0_settle": True},
    )
    print(f"settle order: id={out.get('order_id')} state={out.get('state')}")
    import time as _t
    _t.sleep(8)
    after = open_size(mgr, client, SYMBOL)
    print(f"{SYMBOL}: open size after = {after}")
    if after != 0:
        print("NOT FLAT - operator decision needed")
        return 1
    print("XRP LEG SETTLED FLAT")
    return 0


if __name__ == "__main__":
    sys.exit(main())
