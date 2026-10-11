"""Prove the testnet symbol->product_id map covers the approved roster.

Regression guard for the 2026-10-10 fix: the resolver only mapped
BTCUSD/ETHUSD, so the other four roster symbols (incl. XRPUSD) died at
_order_id() before any order reached the wire. This asserts every roster
symbol resolves on testnet AND that a non-roster perp is still refused
(the map must never widen to equities/memecoins we must not auto-trade).

Read-only: it never touches the network to place anything, and never
arms safety.
"""

from __future__ import annotations

from execution.order_manager import OrderManager, resolve_product_ids
from execution.safety import ExecutionSafety


ROSTER = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD")
NON_ROSTER = ("QQQUSD", "NVDAUSD", "SHIBUSD")


def main() -> int:
    resolved = resolve_product_ids("testnet")
    print("resolved testnet map:", resolved)

    mg = OrderManager(ExecutionSafety(), env="testnet")
    print("environment:", mg.environment.env)

    ok = True
    print("\nROSTER (must all resolve):")
    for symbol in ROSTER:
        try:
            print(f"  {symbol:8s} -> {mg._product_id(symbol)}")
        except Exception as exc:  # noqa: BLE001 - proof script
            ok = False
            print(f"  {symbol:8s} FAILED: {exc}")

    print("\nNON-ROSTER (must all refuse):")
    for symbol in NON_ROSTER:
        try:
            mg._product_id(symbol)
            ok = False
            print(f"  {symbol:8s} WRONGLY MAPPED -> {resolved.get(symbol)}")
        except Exception:  # noqa: BLE001 - proof script
            print(f"  {symbol:8s} correctly refused")

    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
