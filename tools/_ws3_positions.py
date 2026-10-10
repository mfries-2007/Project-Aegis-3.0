"""WS3 rehearsal cleanup: report open testnet positions for the roster.
Read-only: prints positions only, never closes."""
import sys

from dotenv import load_dotenv

from core.paths import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from execution.order_manager import OrderManager  # noqa: E402

ROSTER = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD")


def main() -> int:
    try:
        from execution.order_manager import OrderManager
        from execution.config import resolve_environment
        from execution.safety import ExecutionSafety

        environment = resolve_environment("testnet")
        safety = ExecutionSafety(component="ws3-position-check")
        safety.arm("read-only position check (no orders placed)")
        mgr = OrderManager(safety, env="testnet")
        client = mgr.client
    except Exception as exc:  # noqa: BLE001
        print(f"NO-CLIENT {exc}")
        return 2
    payload = None
    for symbol in ROSTER:
        try:
            pid = mgr._product_id(symbol)
        except Exception as exc:  # noqa: BLE001
            print(f"{symbol}: no product id ({exc})")
            continue
        try:
            payload = client.get(
                "/v2/positions", params={"product_id": pid})
        except Exception as exc:  # noqa: BLE001
            print(f"{symbol}: positions error ({exc})")
            continue
        rows = (payload or {}).get("result") or []
        if isinstance(rows, dict):
            rows = [rows]
        norm = []
        for r in rows:
            if isinstance(r, dict):
                norm.append(r)
        rows = norm
        open_rows = [r for r in rows if abs(float(r.get("size") or 0)) > 0]
        print(f"{symbol}: total={len(rows)} open={len(open_rows)}")
        for row in open_rows:
            print(row)
    return 0


if __name__ == "__main__":
    sys.exit(main())
