"""Hold the source edit lock for this session's files until released.

AGENTS.md requires claiming a file from inside the process that is
alive while the editing happens. The editing here is done by the agent
tooling (a separate process), so this holder stands in: it acquires
the locks, stays alive (proving liveness to any other agent's
`source_lock status`), and releases when tools/_session_lock_holder.RELEASE
appears or after the timeout.
"""

import sys
import time
from pathlib import Path

from core.source_lock import SourceBusy, edit_lock

FILES = [
    "decision/risk/liquidation.py",
    "decision/decision_engine.py",
    "decision/exit_policy.py",
    "app/services/always_on_scanner.py",
    "app/services/symbol_service.py",
]

RELEASE = Path("tools/_session_lock_holder.RELEASE")
TIMEOUT_SECONDS = 3600


def main():
    RELEASE.unlink(missing_ok=True)
    held = []
    try:
        for path in FILES:
            lock = edit_lock(path)
            lock.__enter__()
            held.append(lock)
        print("[LOCK-HOLDER] acquired:", ", ".join(FILES), flush=True)
        deadline = time.time() + TIMEOUT_SECONDS
        while time.time() < deadline and not RELEASE.exists():
            time.sleep(2.0)
        print("[LOCK-HOLDER] releasing", flush=True)
    except SourceBusy as error:
        print("[LOCK-HOLDER] BUSY:", error, flush=True)
        sys.exit(2)
    finally:
        for lock in reversed(held):
            try:
                lock.__exit__(None, None, None)
            except Exception:
                pass
        RELEASE.unlink(missing_ok=True)
        print("[LOCK-HOLDER] released", flush=True)


if __name__ == "__main__":
    main()
