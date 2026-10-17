"""Read-only venue probe: live product IDs and REST round-trip time.

P2.6. Before a live order is pointed at the production venue, two facts
should be *read* from it rather than assumed from a static map:

1. **Product IDs.** `execution/order_manager.PRODUCT_IDS` is a static
   map (27, 3136, 14823, 14745, 14969, 123006). If production renumbers a
   contract, an order for XRPUSD would be sent against whatever that id
   now means. This fetches `/v2/products` from each environment and
   reports every roster symbol whose live id disagrees with the map.
2. **Latency.** The order path is bounded by REST round-trip time. This
   samples a tiny public read (`/v2/products?page_size=1`) on both
   so "testnet is fast" is measured, not inferred.

STAGED, NOT ENABLED. The tool changes nothing: no env var, no order, no
write to the static maps. It only reports, and exits non-zero when the
live map disagrees with the static one -- so wiring it into CI later is a
decision, not an accident. The static fallback stays the shipped path.

Usage:
    python -X utf8 -m tools.venue_probe            # both environments
    python -X utf8 -m tools.venue_probe --json     # machine-readable
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from config.constants import DEFAULT_SYMBOLS
from core.paths import DATA_DIR
from exchange.endpoints import BASE_URL as LIVE_BASE_URL
from execution.config import TESTNET_BASE_URL
from execution.order_manager import PRODUCT_IDS, TESTNET_PRODUCT_IDS

TIMEOUT_SECONDS = 10
LATENCY_SAMPLES = 5
# `/v2/time` answers 404 on this venue (measured 2026-10-17), so the
# sample path is the smallest public read that actually responds.
LATENCY_PATH = "/v2/products?page_size=1"


def _get(base, path):
    """One unauthenticated GET; returns (parsed, elapsed_ms)."""
    started = time.perf_counter()
    with urllib.request.urlopen(base + path, timeout=TIMEOUT_SECONDS) as response:
        body = json.loads(response.read().decode("utf-8"))
    return body, (time.perf_counter() - started) * 1000.0


def live_products(base):
    payload, _elapsed = _get(base, "/v2/products")
    rows = payload.get("result") or []
    found = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").upper()
        if not symbol:
            continue
        # A malformed id is skipped, not fatal: this is a read-only
        # probe, and one bad row must not hide the other 1,000.
        try:
            found[symbol] = int(row.get("id"))
        except (TypeError, ValueError):
            continue
    return found


def latency(base, samples=LATENCY_SAMPLES):
    """Public-endpoint RTT, in ms. Empty list when the venue is unreachable."""
    values = []
    for _ in range(samples):
        try:
            _payload, elapsed = _get(base, LATENCY_PATH)
            values.append(elapsed)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue
    return values


def _summary(values):
    if not values:
        return None
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "min_ms": round(ordered[0], 1),
        "median_ms": round(statistics.median(ordered), 1),
        "p95_ms": round(ordered[min(len(ordered) - 1,
                                    int(round(0.95 * (len(ordered) - 1))))], 1),
        "max_ms": round(ordered[-1], 1),
    }


def probe(label, base, static_map, roster):
    print(f"\n== {label} ({base}) ==")
    result = {"base": base, "products": None, "latency": None, "diffs": {}}
    try:
        products = live_products(base)
        result["products"] = products
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        print(f"  product read FAILED: {error}")
        products = None

    if products is not None:
        print(f"  {len(products)} product(s) listed")
        diffs = {}
        for symbol in roster:
            live = products.get(symbol)
            static = static_map.get(symbol)
            if live is None:
                diffs[symbol] = {"live": None, "static": static}
                print(f"  {symbol:8s} MISSING at the venue "
                      f"(static {static})")
            elif static is not None and int(live) != int(static):
                diffs[symbol] = {"live": live, "static": static}
                print(f"  {symbol:8s} MISMATCH live={live} static={static}")
        result["diffs"] = diffs
        if not diffs:
            print("  every roster symbol matches the static map")
        extras = sorted(set(products) - set(roster))
        if extras:
            print(f"  (other venue products, not on the roster: "
                  f"{', '.join(extras[:10])})")

    values = latency(base)
    summary = _summary(values)
    result["latency"] = summary
    if summary:
        print(f"  {LATENCY_PATH} RTT: n={summary['n']} "
              f"min={summary['min_ms']} ms "
              f"median={summary['median_ms']} ms p95={summary['p95_ms']} ms")
    else:
        print("  latency: no successful sample")

    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true",
                        help="print the record and skip the human summary")
    args = parser.parse_args(argv)

    roster = [str(symbol).upper() for symbol in DEFAULT_SYMBOLS]
    record = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "enabled": False,  # staged: this probe never changes the shipped path
        "roster": roster,
        "live": probe("PRODUCTION", LIVE_BASE_URL, PRODUCT_IDS, roster),
        "testnet": probe("TESTNET", TESTNET_BASE_URL, TESTNET_PRODUCT_IDS,
                         roster),
    }

    out = Path(DATA_DIR) / "execution" / "venue_probe.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(record, indent=2))
    else:
        print(f"\nrecord: {out}")

    mismatches = record["live"]["diffs"]
    if mismatches:
        print(f"\nRESULT: production map disagrees on {sorted(mismatches)} "
              f"-- do NOT point a live order at it")
        return 1
    if record["live"]["products"] is None:
        print("\nRESULT: production product list unreadable; nothing asserted")
        return 2
    print("\nRESULT: production ids match the static map")
    return 0


if __name__ == "__main__":
    sys.exit(main())
