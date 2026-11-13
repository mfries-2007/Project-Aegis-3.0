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
"""

from __future__ import annotations

import ctypes
import sys

MUTEX_NAME = r"Local\AegisAppMain"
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


if __name__ == "__main__":
    _mutex = _acquire_single_instance()
    if _mutex is None:
        print(f"[BOOT] another AEGIS instance owns {MUTEX_NAME}; exiting", flush=True)
        sys.exit(0)

    from app.application import run

    run()
