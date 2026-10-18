"""
AEGIS backtest driver — runs the four in-scope legs ONE AT A TIME.

Usage:
    python -X utf8 -m tools.run_selected_backtests

Environment (optional — these model the account's actual entitlement, so
only set what is truly enrolled; the default is taker + offer off):
    AEGIS_BACKTEST_ENTRY_LEG=maker|taker|rest        (default: taker)
    AEGIS_SCALPER_OFFER=1                            (only if ENROLLED)

One launcher runs per invocation so the engine lock is not contended and
each export carries its own fee schedule + exit policy + code fingerprint.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# Run from the workspace root so the launchers' 'app.*' imports resolve.
WORKSPACE = Path(__file__).resolve().parents[1]

LEG_CLI = {
    "XRP_SWING": (
        sys.executable, "-X", "utf8",
        str(WORKSPACE / "backtesting" / "backtest_launcher" / "launch_xrp_swing_1m_30d.py"),
    ),
    "XRP_SCALP": (
        sys.executable, "-X", "utf8",
        str(WORKSPACE / "backtesting" / "backtest_launcher" / "launch_xrp_scalp_1m_30d.py"),
    ),
    "DOGE_SWING": (
        sys.executable, "-X", "utf8",
        str(WORKSPACE / "backtesting" / "backtest_launcher" / "launch_doge_swing.py"),
    ),
    "DOGE_SCALP": (
        sys.executable, "-X", "utf8",
        str(WORKSPACE / "backtesting" / "backtest_launcher" / "launch_doge_scalp.py"),
    ),
}

ORDER = ["XRP_SWING", "XRP_SCALP", "DOGE_SWING", "DOGE_SCALP"]


def main():
    env = os.environ.copy()
    for key in ("AEGIS_BACKTEST_ENTRY_LEG", "AEGIS_SCALPER_OFFER"):
        if key in os.environ:
            env[key] = os.environ[key]
    # The launchers import 'app.*', so run with the workspace on PYTHONPATH.
    env["PYTHONPATH"] = str(WORKSPACE)

    failures: list[str] = []
    for leg in ORDER:
        cmd = LEG_CLI[leg]
        print("\n" + "=" * 70)
        print(f"RUNNING {leg}")
        print("cmd:", " ".join(cmd))
        print("env:", {k: v for k, v in env.items() if k.startswith("AEGIS") or k == "PYTHONPATH"})
        print("=" * 70)
        proc = subprocess.run(cmd, cwd=str(WORKSPACE), env=env)
        if proc.returncode != 0:
            failures.append(leg)
            print(f"[{leg}] FAILED with exit {proc.returncode}")

    print("\n" + "=" * 70)
    print("RESULTS")
    print("=" * 70)
    if failures:
        print("FAILED:", ", ".join(failures))
        sys.exit(1)
    print("ALL FOUR LEGS RAN OK")
    sys.exit(0)


if __name__ == "__main__":
    main()
