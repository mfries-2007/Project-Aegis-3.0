"""Stress wave 2 (2026-10-21): the three cells wave 1 could not run.

Wave 1's chain finished XRPUSD_SWING, then the ETH follower (queued on
the engine lock) claimed it before the other three cells could start,
so they refused with EngineBusy rather than double-running the engine.
This wave queues behind the ETH run the same way: poll the lock until
it is free (or its holder is provably dead -- a crashed ETH run must
not wedge the queue forever), then run the remaining cells one at a
time. Each cell's sidecar is written by tools.stress_42 itself when
that cell finishes, so partial progress survives an interruption.
"""

import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")
from core import engine_lock  # noqa: E402

CELLS = [
    "XRPUSD_SCALP",
    "DOGEUSD_SWING",
    "DOGEUSD_SCALP",
]
LOG = Path("data/reports/stress_42_chain_2026_10_21.log")


def wait_for_lock():
    while True:
        holder = engine_lock.holder()
        if holder is None or not holder.get("alive"):
            return  # free, or held by a provably dead pid (stress_42 breaks it)
        time.sleep(60)


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8", buffering=1) as log:
        log.write("=== wave2: waiting for engine lock ===\n")
        wait_for_lock()
        log.write("=== wave2: lock acquired path clear ===\n")
        for cell in CELLS:
            log.write(f"=== {cell} start ===\n")
            result = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    "-m",
                    "tools.stress_42",
                    f"data/backtests/{cell}_latest.json",
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            log.write(f"=== {cell} exit={result.returncode} ===\n")
        log.write("WAVE2_DONE\n")


if __name__ == "__main__":
    main()
