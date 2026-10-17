"""P0-1: flatten every open testnet position on the roster with
reduce-only market closes. One symbol at a time, each close verified
before moving on. Exits non-zero if ANY leg remains open.

The final check is a fresh VENUE read, not the absence of exceptions
from the closes above: an order can be accepted and still leave a leg
(partial fill, propagation delay), so "no exception" is not "flat".
Requires AEGIS_EXEC_ARMED=1 in the environment for arm() -- the same
two-key rule every other order path follows.
"""
import sys
import time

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
    # P0.6 asks for an assertion, so assert on the only source that can
    # answer it: the venue. Three reads, ten seconds apart, because a
    # market close can take a moment to settle.
    legs = []
    for attempt in range(1, 4):
        legs = open_positions_reader(mgr.client)()
        if legs is None:
            print(f"VERIFY-FAILED attempt {attempt}: position read "
                  f"returned no data (not the same as flat)")
        elif not legs:
            print(f"BOOK FLAT: the venue reports 0 open legs "
                  f"(read {attempt} of 3)")
            return 0
        else:
            print(f"attempt {attempt}: venue still reports {len(legs)} "
                  f"leg(s): {[(leg['symbol'], leg['quantity']) for leg in legs]}")
        if attempt < 3:
            time.sleep(10)
    print(f"REMAINING: close_errors={remaining} "
          f"venue={[(leg['symbol'], leg['quantity']) for leg in legs or []]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
