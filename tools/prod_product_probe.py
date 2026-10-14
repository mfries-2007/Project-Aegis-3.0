"""2.6 Prod product-ID fetch + latency probe (read-only).

Read-only against the PUBLIC production products endpoint (no auth, no
secret, no order). Per roster symbol it reports:

  * the venue's product id vs the hardcoded execution.order_manager.PRODUCT_IDS
    (the map resolve_product_ids("live") hands out without ever re-verifying),
  * the venue's contract spec (tick_size, contract_value) vs
    config.instruments.InstrumentSpec.validate_specs -- the sanctioned check,
  * the round-trip latency of the fetch (the "latency probe" half of 2.6).

Design rules:
  - FAILS SOFT. Endpoint unreachable (DNS/network) is reported as UNREACHABLE
    and is NEVER treated as a pass; nothing crashes. The 2026-10 session saw
    api.india.delta.exchange fail DNS resolution repeatedly.
  - No credentials are read or sent; the products endpoint is public.

Exit codes (CI-usable): 0 = every roster spec/id matches and reachable;
1 = at least one mismatch; 2 = endpoint unreachable.
"""

import json
import sys
import time
import urllib.error
import urllib.request

from config.constants import DEFAULT_SYMBOLS
from config.instruments import get_spec
from execution.config import LIVE_BASE_URL

PRODUCTS_URL = f"{LIVE_BASE_URL}/v2/products"
TIMEOUT_S = 15


def fetch_products():
    """Return (rows, latency_ms). Raises on network/DNS failure."""
    started = time.perf_counter()
    with urllib.request.urlopen(PRODUCTS_URL, timeout=TIMEOUT_S) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    latency_ms = (time.perf_counter() - started) * 1000.0
    rows = payload.get("result", payload)
    if not isinstance(rows, list):
        rows = []
    return rows, latency_ms


def main():
    # Import here so a syntax/import error does not mask the network path.
    from execution.order_manager import PRODUCT_IDS

    roster = set(DEFAULT_SYMBOLS)

    try:
        rows, latency_ms = fetch_products()
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as error:
        print("PROD PRODUCT/LATENCY PROBE")
        print("=" * 60)
        print(f"endpoint: {PRODUCTS_URL}")
        print(f"RESULT:   UNREACHABLE -- {error}")
        print("          NOT a pass. Nothing was verified against the venue.")
        print("          (Per docs: verify manually or rerun when the DNS/")
        print("          network issue is resolved.)")
        return 2

    venue = {
        row.get("symbol"): row
        for row in rows
        if isinstance(row, dict)
        and row.get("symbol") in roster
        and row.get("contract_type") == "perpetual_futures"
    }

    print("PROD PRODUCT/LATENCY PROBE (read-only, public endpoint)")
    print("=" * 60)
    print(f"endpoint: {PRODUCTS_URL}")
    print(f"latency:  {latency_ms:.1f} ms")
    print(f"roster:   {len(roster)} symbols; venue returned {len(venue)}")
    print("-" * 60)
    print(f"{'symbol':9} {'config_id':>9} {'prod_id':>8} {'spec':>6} {'id_ok':>6}")

    mismatches = []
    for sym in sorted(roster):
        row = venue.get(sym)
        if row is None:
            print(f"{sym:9} {'--':>9} {'--':>8} {'MISSING':>6} {'--':>6}")
            mismatches.append(f"{sym}: not on prod /v2/products")
            continue

        prod_id = row.get("id")
        expected_id = PRODUCT_IDS.get(sym)
        id_ok = "OK" if prod_id == expected_id else "MISMATCH"

        spec = get_spec(sym)
        spec_ok = "??"
        if spec is not None and row.get("tick_size") is not None:
            spec_ok = (
                "OK"
                if spec.validate_specs(row.get("contract_value"), row.get("tick_size"))
                else "MISMATCH"
            )

        print(f"{sym:9} {str(expected_id):>9} {str(prod_id):>8} {spec_ok:>6} {id_ok:>6}")

        if id_ok == "MISMATCH":
            mismatches.append(
                f"{sym}: prod id {prod_id} != PRODUCT_IDS[{sym}]={expected_id}"
            )
        if spec_ok == "MISMATCH":
            mismatches.append(f"{sym}: contract spec differs from config.instruments")

    print("-" * 60)
    if mismatches:
        print("MISMATCHES:")
        for item in mismatches:
            print(f"  - {item}")
        print("VERDICT: FAIL -- the hardcoded map/spec disagrees with the venue.")
        return 1

    print("VERDICT: OK -- every roster id and spec matches the production venue.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
