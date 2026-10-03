"""AEGIS desktop entry point."""

import os

from app.application import run
from core.launcher import Launcher

# Kept at module scope for the process lifetime: if this went out of scope
# the OS handle could be released and the guard would stop working.
_MUTEX_HANDLE = None


def _acquire_single_instance():
    """Return True if this process may run, False if one already is.

    Windows only: two AEGIS instances corrupt the record. Both write the
    same SQLite rows and the same JSONL under data/, so every trade from a
    doubled instance is counted twice, and the file contention produces
    the "candle persist failed [Errno 22]" errors in the log. Multiple
    instances were observed (four at once), which is why this exists.

    Uses a named mutex, which the OS releases automatically if the process
    dies — so a crash never leaves the app permanently blocked, and the
    watchdog's relaunch still works.

    Returns None when the guard cannot decide (non-Windows, or the call
    fails), which is treated as "allow" so the app is never bricked by a
    guard bug.
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = [
            wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR,
        ]
        handle = kernel32.CreateMutexW(None, False, r"Global\AEGIS_SingleInstance")
        if not handle:
            return None
        # 183 = ERROR_ALREADY_EXISTS
        if ctypes.get_last_error() == 183:
            kernel32.CloseHandle(handle)
            return False
        return handle
    except Exception:  # noqa: BLE001 - a guard must never block startup
        return None


def main() -> None:
    global _MUTEX_HANDLE

    verdict = _acquire_single_instance()
    if verdict is False:
        print(
            "AEGIS is already running (single-instance guard). "
            "Exiting instead of starting a second copy."
        )
        return

    _MUTEX_HANDLE = verdict
    Launcher().initialize()
    run()


if __name__ == "__main__":
    main()
