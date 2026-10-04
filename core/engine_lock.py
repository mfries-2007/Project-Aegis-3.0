"""Machine-wide admission lock for the backtest engine.

WHY THIS EXISTS
---------------
`backtest_output/run_round.sh` has taken a pid lock
(`backtest_output/round.lock`) since the 2026-09-26 double-round
incident. It only guards *itself*. `tools/run_round_legs.py` never
looked at that lock, so on 2026-10-03 a second orchestrator started
at 20:47 while a locked round had been running since 19:57. Two full
backtest engines then shared a 4-core laptop with VS Code and the
desktop app.

Measured consequence, from `Get-Process CPU` deltas on the two pids:

    engine A (locked round,  ETH swing leg)  4.4% of one core
    engine B (unlocked      round)          14% of one core

The locked leg reported 62 -> 162 ms/candle as engine B ramped up.
Combined with 1.16 GB free of 11.78 GB the leg was starved for 11h49m
and finished under a third of its logged rate. Nothing about the
engine's own arithmetic changed; it simply never got CPU.

So the lock moves from "one shell script guards itself" to "any
backtest engine, from any entry point, must take this". That is the
only version of the guard that survives someone running
`python -m tools.run_round_legs` by hand at 20:47.

IT IS ADVISORY, NOT A MUTEX
---------------------------
It coordinates AEGIS processes against each other. It does not stop
the OS from scheduling, and it is not a substitute for having enough
cores. One engine at a time is the correct target for a 4-core /
12 GB machine; two is a 2x slowdown plus an OOM risk, not a speedup.

STALE LOCKS ARE RECOVERED, NEVER WAITED ON
-----------------------------------------
A crashed engine must not block the next night. The lock stores its
own pid and start time; a lock whose pid is provably dead is taken
over. Proven dead means the pid is absent from the OS process table --
which on Windows needs ctypes, because `os.kill(pid, 0)` there
*terminates* the target rather than probing it (CPython maps any
signal other than CTRL_C_EVENT/CTRL_BREAK_EVENT onto
TerminateProcess). Getting that wrong would kill the running round
from the very code meant to protect it.
"""

import contextlib
import ctypes
import errno
import json
import os
import socket
import sys
import time
from pathlib import Path

from core.paths import DATA_DIR

# Shared across every entry point, and deliberately NOT under
# backtest_output/: that directory is per-run and gets cleaned.
LOCK_PATH = Path(DATA_DIR) / "backtest_engine.lock"

# Probe liveness every this often while waiting rather than spinning.
_POLL_SECONDS = 2.0

# Largest pid any supported OS can hand out. Windows uses a DWORD and
# Linux caps pid_max well below this; anything larger cannot be live,
# so it is answered without touching the OS.
_MAX_PID = 2 ** 32 - 1

# How long to keep retrying a takeover before giving up. The race we
# are covering is "process died, its lock file is still on disk", which
# resolves in milliseconds; anything longer means the file is not
# stale but held by a live engine that is slow to answer.
_TAKEOVER_ATTEMPTS = 5


class EngineBusy(RuntimeError):
    """Another backtest engine holds the machine."""


def _pid_alive_windows(pid):
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    kernel32 = ctypes.windll.kernel32  # noqa: PLC0415 - Windows only
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        # ERROR_ACCESS_DENIED (5) means the process exists but belongs
        # to another user/elevation level. Refusing to call that dead
        # is the safe answer: we would rather wait than evict a live
        # engine.
        return kernel32.GetLastError() == 5
    try:
        from ctypes import wintypes  # noqa: PLC0415 - Windows only

        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _pid_alive_posix(pid):
    try:
        os.kill(pid, 0)
    except OSError as exc:
        return exc.errno == errno.EPERM
    return True


def pid_alive(pid):
    """True if `pid` is a live process. Never raises.

    Three outcomes, and the distinction matters:

      * parses to a pid the OS knows about   -> that answer
      * parses to a pid the OS does not have -> False (genuinely dead)
      * does not parse at all                -> True (UNKNOWN, and
        unknown must read as alive, or a corrupt lock file silently
        evicts a live engine)

    Every early return below is one of those three. Nothing here is
    allowed to raise: a probe that crashes would take the caller's
    round with it.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        if pid is None or pid == "":
            # No pid at all: an empty or null holder. Definitively not
            # a running engine, so it must not wedge the next round.
            return False
        # Not a pid at all -- e.g. a truncated lock file. Unknown.
        return True
    if pid <= 0:
        return False
    # No OS has a pid this large. Without the guard the probe overflows
    # its argument type, the exception handler below fires, and a value
    # that is provably dead reads as "alive".
    if pid > _MAX_PID:
        return False
    try:
        if os.name == "nt":
            return _pid_alive_windows(pid)
        return _pid_alive_posix(pid)
    except Exception:  # noqa: BLE001 - a failed probe must not kill a round
        # Unknown is treated as ALIVE so a probe failure degrades to
        # "wait", never to "evict someone else's engine".
        return True


def _payload():
    return json.dumps({
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "acquired": time.time(),
        "acquired_iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })


def _holder():
    """(pid, raw) of the current holder, or (None, None)."""
    try:
        raw = LOCK_PATH.read_text(encoding="utf-8")
    except OSError:
        return None, None
    try:
        pid = int(json.loads(raw).get("pid"))
    except (ValueError, AttributeError):
        # Unreadable or truncated: still a holder, we just cannot prove
        # it stale. Caller treats unknown pid as alive.
        return None, raw
    return pid, raw


def _try_take():
    """One atomic create attempt. True if we now own the lock."""
    try:
        fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    except OSError as exc:  # pragma: no cover - unwritable data dir
        if exc.errno in (errno.EACCES, errno.EROFS, errno.EPERM):
            return True  # cannot lock; do not block the round on it
        raise
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_payload())
    except OSError:
        # We still created the file, so we still own it.
        pass
    return True


def _break_stale():
    """Remove the lock only if its holder is provably dead."""
    pid, raw = _holder()
    if pid is None:
        return False  # cannot prove it dead
    if pid_alive(pid):
        return False
    # A pid on another host tells us nothing about this one.
    try:
        host = json.loads(raw).get("host")
    except (ValueError, AttributeError):
        host = None
    if host and host != socket.gethostname():
        return False
    with contextlib.suppress(OSError):
        LOCK_PATH.unlink()
        return True
    return False


def acquire(wait=False, timeout=None, poll=_POLL_SECONDS):
    """Take the engine lock, or raise EngineBusy.

    wait=True   block until it is free (the continuous runner wants
                this: it should queue, not give up).
    timeout     seconds to wait when wait=True; None waits forever.

    NOT re-entrant, deliberately: a second acquire from the same
    process sees its own lock file, judges the holder alive -- which
    it is -- and raises EngineBusy. That is the documented contract
    (tests/test_engine_lock.py pins it) and it is the safe direction to
    fail. Callers that legitimately nest -- the engine guard inside an
    orchestrator that already holds the lock -- ask
    `machine_guard()`, which knows how to recognise our own pid.
    """
    deadline = None if timeout is None else time.monotonic() + timeout
    attempts = 0
    while True:
        if _try_take():
            return True
        attempts += 1
        if attempts <= _TAKEOVER_ATTEMPTS and _break_stale():
            if _try_take():
                return True
        if not wait:
            pid, _ = _holder()
            holder = f"pid {pid}" if pid else "an unknown holder"
            raise EngineBusy(
                f"another backtest engine is already running ({holder}); "
                f"lock file {LOCK_PATH}. This machine runs ONE engine at a "
                f"time: two engines on 4 cores is slower than one, not faster."
            )
        if deadline is not None and time.monotonic() >= deadline:
            pid, _ = _holder()
            raise EngineBusy(
                f"timed out after {timeout}s waiting for the engine lock "
                f"(held by pid {pid if pid else 'unknown'})"
            )
        time.sleep(poll)


def held_by_us():
    """True when the lock on disk is OURS.

    The only nesting-safe question: "am I already admitted?" The
    alternative -- a re-entrant acquire() -- was tried and reverted. It
    makes a process-global depth counter that leaks between tests and
    turns every later acquire() into a no-op, so a stale depth would
    silently hand a whole test session the machine.
    """
    pid, _ = _holder()
    return pid is not None and pid == os.getpid()


def release():
    """Release, but only if WE hold it. Safe to call unconditionally."""
    pid, _ = _holder()
    if pid is not None and pid != os.getpid():
        return False
    if pid is None:
        # Holder unreadable. Only remove it if it is provably stale,
        # so we never delete a live engine's lock.
        if not _break_stale():
            return False
    with contextlib.suppress(OSError):
        LOCK_PATH.unlink()
        return True
    return False


def holder():
    """Diagnostics: current holder as a dict, or None if free."""
    pid, raw = _holder()
    if pid is None and raw is None:
        return None
    try:
        info = json.loads(raw)
    except (ValueError, TypeError):
        info = {"pid": pid}
    info["alive"] = pid_alive(info.get("pid"))
    return info


@contextlib.contextmanager
def engine_lock(wait=False, timeout=None):
    """Context manager. Yields True if the lock was taken.

    The round must not die because another engine is mid-run -- the
    caller's job is to report and exit cleanly. So this yields False
    rather than raising, and the caller decides.
    """
    try:
        acquire(wait=wait, timeout=timeout)
    except EngineBusy:
        yield False
        return
    try:
        yield True
    finally:
        release()


def _under_pytest():
    """True inside the test suite.

    The gating sweep runs dozens of short backtests in one process. If
    they queued on a machine-wide lock they would serialise against a
    real round the operator is running -- and the round would be the one
    that stalls. Tests are short, single-process and not the thing the
    lock exists for, so they are exempt.
    """
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


@contextlib.contextmanager
def machine_guard(wait_seconds=0.0):
    """Admission control for EVERY engine run, whatever the entry point.

    2026-10-03: `tools/run_round_legs.py` took the lock, but nothing
    else did. A second orchestrator started by hand, or a walk-forward
    tool, or the app's backtest button, walked straight past it -- which
    is precisely the 19:57/20:47 double round this module was written
    for. A lock only guards the paths that take it, and the only path
    that cannot be bypassed is the engine itself.

    Fail-fast by default: loading 136k candles to discover the machine is
    busy is the waste this prevents.
    """
    if _under_pytest():
        yield True
        return
    if held_by_us():
        # An orchestrator already wrapped this round. It holds the
        # admission for us; taking it again would be EngineBusy against
        # our own pid, and releasing it here would free the machine
        # while the other legs are still running.
        yield True
        return
    try:
        acquire(wait=wait_seconds > 0, timeout=wait_seconds or None)
    except EngineBusy as busy:
        raise EngineBusy(
            f"{busy}\nThis refusal is the fix for the 2026-10-03 double "
            f"round. Two engines on this box are ~3x slower than one and "
            f"risk an OOM kill; the running engine keeps its lock."
        ) from None
    try:
        yield True
    finally:
        release()