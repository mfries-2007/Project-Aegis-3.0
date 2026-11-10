"""Sequential stress_42 chain (2026-10-21).

Runs tools.stress_42 over the four M1-gate cells one at a time so the
machine-wide engine lock is never contended. Each cell's sidecar is
written by stress_42 itself when that cell finishes, so partial
progress survives an interruption; only the cell in flight needs a
re-run. The ETH follower (separate process) queues behind this chain
on the engine lock.
"""

import subprocess
import sys
from pathlib import Path

CELLS = [
    "XRPUSD_SWING",
    "XRPUSD_SCALP",
    "DOGEUSD_SWING",
    "DOGEUSD_SCALP",
]
LOG = Path("data/reports/stress_42_chain_2026_10_21.log")


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8", buffering=1) as log:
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
        log.write("CHAIN_DONE\n")


if __name__ == "__main__":
    main()
