"""P0-1b: read-only triage of the three disputed legs (ETH/XRP/PAXG).
For each: latest fills (newest-first) + current position read.
If a close fill exists, the refusal means the book is already flat and
the position read is stale. Prints the verdict, places NO orders."""
import sys

from dotenv import load_dotenv

from core.paths import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from execution.config import resolve_environment  # noqa: E402
from execution.order_manager import OrderManager  # noqa: E402
from execution.safety import ExecutionSafety  # noqa: E402

DISPUTED = ("ETHUSD", "XRPUSD", "PAXGUSD")


def main() -> int:
    resolve_environment("testnet")
    safety = ExecutionSafety(component="p0-triage")
    safety.arm("read-only triage of disputed legs (no orders placed)")
    mgr = OrderManager(safety, env="testnet")
    client = mgr.client
    for symbol in DISPUTED:
        pid = mgr._product_id(symbol)
        pos = client.get(
            "/v2/positions", params={"product_id": pid}) or {}
        fills = client.get(
            "/v2/fills", params={"product_id": pid}) or {}
        prows = pos.get("result") or []
        if isinstance(prows, dict):
            prows = [prows]
        # Same trap as the fee capture: the venue ignores product_id on
        # /v2/fills, so these are filtered before they are shown as this
        # product's fills.
        from execution.realised_fees import fills_for_product

        frows = fills_for_product(fills.get("result") or [], pid)
        print(f"== {symbol} ==")
        for row in prows:
            if isinstance(row, dict):
                print(f"  POS size={row.get('size')} "
                      f"entry={row.get('entry_price')}")
        for fill in frows[:4]:
            if isinstance(fill, dict):
                print(f"  FILL side={fill.get('side')} "
                      f"size={fill.get('size')} "
                      f"price={fill.get('price')} "
                      f"at={str(fill.get('created_at'))[:19]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
