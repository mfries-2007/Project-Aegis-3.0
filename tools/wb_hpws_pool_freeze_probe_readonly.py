"""
Read-only companion for the Woolbug/HPWS kernel pool freeze reopen probe.
This version exists for the archival path and does not edit anything.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def run(command: list[str], *, cwd: Path | None = None) -> str:
    proc = subprocess.run(
        command,
        cwd=str(cwd or REPO_ROOT),
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.stdout + proc.stderr


def main() -> int:
    print("Woolbug / HPWS kernel pool freeze — read-only archival probe\n")
    print("1) Freeze 1 (mergify/renovate rebase):")
    print(run(["git", "log", "--oneline", "-5"]))
    print("\n2) Freeze 2 (HPWS pool):")
    print(run(["git", "log", "--oneline", "--all", "-5"]))
    print("\n3) Archival lookup path under this checkout:")
    print(f"   {REPO_ROOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
