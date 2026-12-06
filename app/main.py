"""AEGIS entry point.

SINGLE INSTANCE (2026-11-13)
----------------------------
Two `-m app.main` processes were found running repeatedly. Neither launcher is
wrong on its own: backtest_output/watchdog.ps1 relaunches the app when the
heartbeat looks stale (a relaunch that takes more than ten minutes to write its
first beat looks exactly like a crash), and every manual start -- including
backtest_output/paper_start.bat -- then adds a second copy beside it. Two apps
mean two paper automations writing one ledger and one database.

A named mutex settles it at the only place every launcher passes through: the
process itself. The second instance exits immediately and says so, whatever
started it.

The kernel32 handle is opened with `use_last_error=True` and the error is read
with `ctypes.get_last_error()`. With plain `windll`, ctypes may make other calls
between `CreateMutexW` and `GetLastError`, which resets the thread's last error
and makes a losing instance believe it won the mutex -- the exact race that
produced the pair in the first place.

Boot-gate health persistence (2026-12-06): AEGIS boot status is written before
the trading loop starts, providing operational visibility into strategy validity,
account projection validity, and datastore health at launch.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

MUTEX_NAME = r"Local\\AegisAppMain"
ERROR_ALREADY_EXISTS = 183

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
_kernel32.CreateMutexW.restype = ctypes.c_void_p


def _acquire_single_instance():
    """Return the mutex handle, or None if another AEGIS app already owns it."""
    handle = _kernel32.CreateMutexW(None, True, MUTEX_NAME)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    if not handle or already:
        if handle:
            _kernel32.CloseHandle(ctypes.c_void_p(handle))
        return None
    return handle


def _run_boot_status():
    """Run boot-gate health check before trading loop starts.

    Direct import of tools.boot_status.main() wrapped in try/except so
    it never blocks app startup. The subprocess spawn is heavyweight and
    could fail or hang, blocking the app from launching.
    """
    try:
        # Ensure project root is on sys.path for the import
        project_root = str(Path(__file__).resolve().parent.parent)
        if project_root not in sys.path:
            sys.path.insert(0, project_root)

        from tools.boot_status import main as _boot_main

        _boot_main()
    except Exception as e:  # noqa: BLE001 - boot must not die
        print(f"[BOOT] health check failed: {e}", flush=True)


def _acquire_single_instance_and_boot():
    """Acquire mutex and run boot status check."""
    handle = _acquire_single_instance()
    if handle is None:
        print(f"[BOOT] another AEGIS instance owns {MUTEX_NAME}; exiting", flush=True)
        sys.exit(0)

    # Run boot-gate health check before trading loop starts
    _run_boot_status()

    return handle


if __name__ == "__main__":
    _handle = _acquire_single_instance_and_boot()

    from app.application import run

    run()
