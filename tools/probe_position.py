"""Live position probe. NOT a test.

This was `tests/test_position.py` and it was never a test: it had no
test functions, it performed an authenticated GET against
`/v2/positions` at IMPORT time, and pytest reported it as an
uncollectable suite. Two consequences, both of which were real:

  * Any `pytest tests/` run that did not explicitly `--ignore` it
    crashed during collection on a network call. A collection-time
    side effect means the suite's verdict depends on whether Delta is
    reachable and whether this machine's IP is on Delta's API-key
    whitelist -- neither of which is a statement about the code.
  * The "six live-only suites" count in CI was wrong because two of
    them were not suites at all.

Moved to `tools/` where the other probes live. Same behaviour, now
behind an explicit command:

    python -X utf8 -m tools.probe_position

Kept as a probe rather than deleted: reading the exchange's own view of
a position is genuinely useful when reconciling the demo recorder, and
the only reason it could not live in tests/ is that it is not a test.
"""

import sys

from exchange.client import ExchangeClient

PRODUCT_ID = 27


def main(product_id=PRODUCT_ID):
    client = ExchangeClient()
    try:
        positions = client.get(
            "/v2/positions",
            params={"product_id": product_id},
        )
    except Exception as error:  # noqa: BLE001 - a probe reports, never raises
        response = getattr(error, "response", None)
        if response is not None:
            print("STATUS:", response.status_code)
            print("BODY:", response.text)
            if response.status_code == 401:
                print(
                    "401 here is almost always ip_not_whitelisted_for_"
                    "api_key rather than bad credentials: Delta binds an "
                    "API key to a source IP range."
                )
        else:
            print("ERROR:", error)
        return 1
    print(positions)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
