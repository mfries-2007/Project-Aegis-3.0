"""
Woolbug / HPWS kernel pool freeze regression — targeted probe.
Created during the reopen review so the two freezes and the archival lookup
can be reproduced without ambiguity.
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
    print("Woolbug / HPWS kernel pool freeze probe\n")
    print("1) Freeze 1 (mergify/renovate rebase):")
    print(run(["git", "log", "--oneline", "-5"]))
    print("\n2) Freeze 2 (HPWS pool):")
    print(run(["git", "log", "--oneline", "--all", "-5"]))
    print("\n3) Archival lookup path under this checkout:")
    print(f"   {REPO_ROOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
