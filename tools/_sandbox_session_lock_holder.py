"""Hold the source edit lock for the sandbox-leverage keystone files.

AGENTS.md requires claiming a file from inside a process that is alive
while the editing happens. A sibling agent (tools/_session_lock_holder)
already holds the shared tier (decision_engine.py, always_on_scanner.py,
liquidation.py, symbol_service.py, exit_policy.py), so this holder claims
ONLY the two NEW, uncontended files this session builds, letting the
lock coordinate us: whoever holds the lock builds the file.

Releases when tools/_sandbox_session_lock_holder.RELEASE appears or after
the timeout, mirroring the sibling holder's contract.
"""

import sys
import time
from pathlib import Path

from core.source_lock import SourceBusy, edit_lock

FILES = [
    "decision/sandbox_leverage.py",
    "tests/test_sandbox_leverage.py",
]

RELEASE = Path("tools/_sandbox_session_lock_holder.RELEASE")
TIMEOUT_SECONDS = 900


def main():
    RELEASE.unlink(missing_ok=True)
    held = []
    try:
        for path in FILES:
            lock = edit_lock(path)
            lock.__enter__()
            held.append(lock)
        print("[SANDBOX-LOCK-HOLDER] acquired:", ", ".join(FILES), flush=True)
        deadline = time.time() + TIMEOUT_SECONDS
        while time.time() < deadline and not RELEASE.exists():
            time.sleep(2.0)
        print("[SANDBOX-LOCK-HOLDER] releasing", flush=True)
    except SourceBusy as error:
        # A file we meant to create is already being built by someone
        # else. Do NOT edit around them -- stand down.
        print("[SANDBOX-LOCK-HOLDER] BUSY:", error, flush=True)
        sys.exit(2)
    finally:
        for lock in reversed(held):
            try:
                lock.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
        RELEASE.unlink(missing_ok=True)
        print("[SANDBOX-LOCK-HOLDER] released", flush=True)


if __name__ == "__main__":
    main()
