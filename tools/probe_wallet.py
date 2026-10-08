"""Live wallet probe. NOT a test.

This was `tests/test_wallet.py` and it was never a test: no test
functions, and it called `DeltaService().get_wallet()` at IMPORT time.
Same hazard as `tools/probe_position.py` -- a `pytest tests/` run that
did not `--ignore` it hit the live API during collection.

    python -X utf8 -m tools.probe_wallet

Note for whoever runs this on a fresh machine: a 401 from Delta is
usually `ip_not_whitelisted_for_api_key`, not bad credentials. API keys
are bound to a source IP range, so the probe works from a whitelisted
network and fails from anywhere else.
"""

import sys


def main():
    try:
        from app.services.delta_service import DeltaService
    except Exception as error:  # noqa: BLE001 - a probe reports, never raises
        print("IMPORT FAILED:", error)
        return 1
    try:
        wallet = DeltaService().get_wallet()
    except Exception as error:  # noqa: BLE001
        print("ERROR:", error)
        return 1
    print(wallet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
