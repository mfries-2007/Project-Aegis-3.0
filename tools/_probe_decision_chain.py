"""Probe the REAL decision pipeline for one symbol (WS1 cell -> WS2 ready):
uses the exact same entrypoint the demo loop uses: AnalysisService.analyze().
"""


import argparse
import json
import os
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from decision.collection_mode import active  # noqa: E402
from app.services.analysis_service import AnalysisService  # noqa: E402


def probe(symbol: str, mode: str, balance: float, seconds: float) -> None:
    os.environ["AEGIS_COLLECTION_MODE"] = "1"
    os.environ.setdefault("AEGIS_EXEC_ENV", "testnet")

    svc = AnalysisService()
    ready = []
    not_ready = []
    skipped = []
    started = time.time()

    while time.time() - started < seconds:
        try:
            res = svc.analyze()
        except Exception as exc:  # noqa: BLE001
            print(f"  ANALYZE-ERROR {symbol}: {exc!r}")
            time.sleep(1)
            continue
        if not isinstance(res, list):
            res = [res]
        for row in res:
            if not isinstance(row, dict):
                continue
            if row.get("execution_ready"):
                ready.append(row)
            elif row.get("skipped"):
                skipped.append(row)
            else:
                not_ready.append(row)

    print(
        f"== {symbol} {mode} collection={active()} window={seconds:.0f}s == "
        f"total={len(ready)+len(not_ready)+len(skipped)} "
        f"ready={len(ready)} not_ready={len(not_ready)} skipped={len(skipped)}"
    )
    for row in ready[:3]:
        print("  READY:", json.dumps(row)[:220])
    for row in not_ready[:3]:
        print("  NOT-READY:", json.dumps(row)[:220])
    for row in skipped[:3]:
        print("  SKIPPED:", json.dumps(row)[:220])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="SOLUSD")
    ap.add_argument("--mode", default="SCALP")
    ap.add_argument("--balance", type=float, default=0.4,
                    help="(kept for API compat; floors are now collection-driven)")
    ap.add_argument("--seconds", type=float, default=45.0)
    args = ap.parse_args()

    probe(args.symbol, args.mode, args.balance, args.seconds)


if __name__ == "__main__":
    main()
