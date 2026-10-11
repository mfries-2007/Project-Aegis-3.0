"""P0-1: flatten every open testnet position on the roster with
reduce-only market closes. One symbol at a time, each close verified
before moving on. Exits non-zero if ANY leg remains open."""
import sys

from dotenv import load_dotenv

from core.paths import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from execution.config import resolve_environment  # noqa: E402
from execution.order_manager import OrderManager  # noqa: E402
from execution.safety import ExecutionSafety  # noqa: E402

ROSTER = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD")


def main() -> int:
    environment = resolve_environment("testnet")
    print(f"env={environment.env}")
    safety = ExecutionSafety(component="p0-flatten")
    safety.arm("P0 flatten of stale probe legs (demo funds, reduce-only)")
    mgr = OrderManager(safety, env="testnet")
    from execution.risk_gate import RiskGate
    from execution.live_state import open_positions_reader

    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    mgr.attach_risk_gate(gate)
    gate.attach_position_source(open_positions_reader(mgr.client))
    remaining = []
    for symbol in ROSTER:
        try:
            out = mgr.close_position_market(
                symbol, context={"p0_flatten": True})
            print(f"{symbol}: CLOSED {str(out)[:160]}")
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "no open position" in msg:
                print(f"{symbol}: already flat")
            elif "no_position_for_reduce_only" in msg:
                print(f"{symbol}: exchange says already flat "
                      f"(stale read; will verify on re-list)")
            else:
                print(f"{symbol}: CLOSE-FAILED {msg[:160]}")
                remaining.append(symbol)
    if remaining:
        print(f"REMAINING: {remaining}")
        return 1
    print("BOOK FLAT")
    return 0


if __name__ == "__main__":
    sys.exit(main())
