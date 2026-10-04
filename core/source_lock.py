"""Per-file write locks, so two agents never edit one file at once.

WHY THIS EXISTS
---------------
`docs/REMAINING_WORK_2026_10_03.txt` I-3, measured on 2026-10-03:

    decision/decision_engine.py was corrupted three times by concurrent
    writes during the 2026-10-03 session and repaired.

and again with `indicators/numpy_engine.py` in the same session. Every
one of those files is decision-critical: `decision_engine.py` is the
single module every signal passes through on its way to an order, and
`numpy_engine.py` backs the indicator maths that ADX, ATR and the EWM
path all read. A splice that survives to a commit is not a crash, it is
a wrong number presented confidently.

Both files compile today. "Compiles" is the problem, not the solution:
the splices this guard exists to prevent are ones where a fragment
lands at a syntactically valid position. A broken import is loud; a
misplaced `if` block is silent.

WHAT A LOCK CAN AND CANNOT DO
----------------------------
This is ADVISORY, exactly like `core/engine_lock.py` for the backtest
engine, and it inherits that module's stated limits:

  * It coordinates agents that cooperate. An agent that never calls
    `acquire()` is not stopped -- the convention is what makes it true,
    and this module is what makes the convention cheap and checkable.
  * It serialises *editing*. It does not serialise reading, and a file
    another agent holds is still readable -- deliberately, because a
    lock that blocked reads would make the tree unusable for everyone
    else while one agent thinks.
  * It cannot make a bad edit good. `verify_sources()` exists for that
    half, and both are needed: the lock prevents the interleaving, the
    verifier catches whatever gets through.

WHY IT IS A SEPARATE MODULE FROM engine_lock
--------------------------------------------
Different resource, different granularity. `engine_lock.py` is one
machine-wide admission token for CPU and RAM, and it is deliberately
coarse because two backtest engines are a throughput problem. Source
files need the opposite: many concurrent editors, each holding a few
files, and the conflict is over CONTENT rather than capacity. Folding
file locks into the engine lock would mean either serialising all
editing behind one token -- destroying the parallelism that makes
multi-agent work worthwhile -- or weakening the engine lock to
per-file, which would let two backtest engines start at once.

It reuses that module's `_pid_alive_windows` / `pid_alive` logic rather
than reimplementing it, including the deliberate asymmetry: a pid that
does not parse reads as ALIVE, because a truncated lock file must never
silently evict a live agent. That rule is right for engines and it is
right for editors.

LOCK LAYOUT
-----------
One directory, one file per claimed source path:

    data/locks/source/<sha1-of-relpath>.json

The filename is a hash of the repo-relative path rather than the path
itself because source paths contain characters that are illegal or
awkward on Windows (`:` from drive letters in an absolute path, and the
backslashes). Hashing also means a path can never escape the lock
directory via `..`. The original path is stored INSIDE the lock file so
`status()` and error messages can name it.

Stale locks are recovered, never waited on: the same rule as the engine
lock, for the same reason. An agent killed mid-edit must not block the
next one until someone notices a file in data/locks/.

THE CONVENTION
--------------
    from core.source_lock import edit_lock

    with edit_lock("decision/decision_engine.py"):
        ...edit...

and to check the tree instead of holding anything:

    python -m core.source_lock status
    python -m core.source_lock verify
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import socket
import time
from pathlib import Path

from core.paths import DATA_DIR, PROJECT_ROOT

# Shared across every entry point, and deliberately NOT under a
# per-run directory: those get cleaned, and cleaning a lock directory
# out from under a live agent reintroduces exactly the interleaving
# this prevents.
LOCK_DIR = Path(DATA_DIR) / "locks" / "source"

_POLL_SECONDS = 0.5

# How many takeover attempts before giving up. The race being covered is
# "process died, lock file still on disk", which resolves immediately;
# anything longer means the lock is held by a live agent.
_TAKEOVER_ATTEMPTS = 3

CREATE_NO_WINDOW = 0x08000000


class SourceBusy(RuntimeError):
    """Another agent holds this file for editing."""


def _relative(path) -> str:
    """Repo-relative POSIX path, or the absolute path if outside the repo.

    Normalising here means every downstream comparison -- lock identity,
    the path stored in the payload, the message a human reads -- uses the
    same string for the same file regardless of how the caller spelled
    it. ``decision\\decision_engine.py`` and ``decision/decision_engine.py``
    are the same file and must not be two different locks.
    """
    p = Path(path)
    try:
        return p.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def lock_path(path) -> Path:
    """Where the lock for this path lives."""
    digest = hashlib.sha1(
        _relative(path).encode("utf-8")
    ).hexdigest()[:16]
    return LOCK_DIR / f"{digest}.json"


def _payload(path) -> str:
    return json.dumps({
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "path": _relative(path),
        "acquired": time.time(),
        "acquired_iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })


def _read(lock: Path):
    """(pid, raw) for a lock file, or (None, None). Never raises.

    The pid slot carries THREE distinguishable states, and collapsing
    them is a bug this function was written to avoid:

      * a real int          -> a live or dead agent, ask pid_alive()
      * None, file EMPTY    -> no holder was ever written; dead
      * a non-empty string  -> TRUNCATED, i.e. a writer died mid-write;
                               UNKNOWN, and unknown must read as ALIVE

    Returning None for the truncated case would hand `pid_alive` the
    "empty holder" branch, which it documents as "definitively not a
    running engine" -- and that would let a lock file damaged by a
    half-finished write evict the agent that is still editing. So the
    raw text is passed through as the pid value on purpose: `int()`
    fails on it, and `pid_alive` resolves unparseable-non-empty to
    alive. Same rule, same reason, as core/engine_lock.
    """
    try:
        raw = lock.read_text(encoding="utf-8")
    except OSError:
        return None, None
    if not raw.strip():
        return None, raw
    try:
        pid = int(json.loads(raw).get("pid"))
    except (ValueError, AttributeError, TypeError):
        return raw.strip(), raw  # truncated -> reads as UNKNOWN/alive
    return pid, raw


def _try_take(lock: Path, path) -> bool:
    """One atomic create attempt. True if we now own it.

    ``O_EXCL`` is what makes this safe rather than merely likely: two
    agents can both observe "no lock file" and both proceed to write,
    and only the exclusive create makes exactly one of them win.
    """
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if os.name == "nt":
        flags |= getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(lock), flags, 0o644)
    except FileExistsError:
        return False
    except OSError:
        # An unwritable lock directory must not silently allow
        # unserialised editing. Fail closed.
        raise
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_payload(path))
    except OSError:
        # We created it, so we own it; best-effort cleanup only.
        with contextlib.suppress(OSError):
            lock.unlink()
        raise
    return True


def _break_stale(lock: Path) -> bool:
    """Remove a lock whose holder is provably dead. True if removed.

    Delegates the liveness question to `engine_lock.pid_alive`, which
    documents the three outcomes and, critically, reads an UNPARSEABLE
    pid as alive so a truncated file cannot evict a live agent.
    """
    from core.engine_lock import pid_alive  # noqa: PLC0415 - avoids a cycle

    pid, raw = _read(lock)
    if raw is None:
        return False  # no file, nothing stale to break
    if pid_alive(pid):
        return False
    with contextlib.suppress(OSError):
        lock.unlink()
        return True
    return False


def acquire(path, wait: bool = False, timeout=None):
    """Claim `path` for editing.

    Raises `SourceBusy` naming the holder if a live agent has it.
    With ``wait=True`` polls until ``timeout`` seconds elapse.

    Re-entrant within a process: a file this process already holds is
    granted again, so nested helpers do not deadlock against each other.

    Deliberately NOT counted. `core/engine_lock.py` tried a re-entrant
    depth counter and reverted it, for a reason that applies here
    verbatim: the counter "leaks between tests and turns every later
    acquire() into a no-op, so a stale depth would silently hand a
    whole session the resource". A leaked depth here would mean an agent
    editing a file no other agent can see it editing. Idempotence needs
    no bookkeeping and cannot leak; `release()` is idempotent to match.
    """
    from core.engine_lock import pid_alive  # noqa: PLC0415

    lock = lock_path(path)
    deadline = None if timeout is None else time.monotonic() + float(timeout)

    while True:
        if _try_take(lock, path):
            return lock
        pid, raw = _read(lock)
        if pid is not None and pid == os.getpid():
            # Ours already -- another thread, or a nested helper. Not busy.
            return lock
        if not pid_alive(pid) and _break_stale(lock):
            continue
        if not wait:
            raise SourceBusy(_busy_message(path, pid, raw))
        if deadline is not None and time.monotonic() >= deadline:
            raise SourceBusy(_busy_message(path, pid, raw))
        time.sleep(_POLL_SECONDS)


def _busy_message(path, pid, raw) -> str:
    who = "unknown holder"
    try:
        info = json.loads(raw) if raw else {}
        host = info.get("host") or "?"
        when = info.get("acquired_iso") or "?"
        who = f"pid {pid} on {host} since {when}"
    except (ValueError, TypeError, AttributeError):
        who = f"pid {pid}" if pid else "an unreadable holder"
    return (
        f"{_relative(path)} is held for editing by {who}. "
        "Another agent is mid-edit on this file; editing it now can "
        "splice the two edits together. Wait, or edit a different file."
    )


def release(path) -> bool:
    """Release, but only if WE hold it. Safe to call unconditionally.

    Idempotent, and it is the ONLY exit path -- there is no depth to
    unwind, so nested `edit_lock` blocks cannot leave a lock behind or
    drop one another early.
    """
    lock = lock_path(path)
    pid, _raw = _read(lock)
    if pid is not None and pid != os.getpid():
        return False
    with contextlib.suppress(OSError):
        lock.unlink()
        return True
    return False


def held(path) -> bool:
    """True when this file is locked for editing by anyone, including us."""
    return lock_path(path).exists()


def held_by_us(path) -> bool:
    """True when WE hold this file."""
    pid, _raw = _read(lock_path(path))
    return pid is not None and pid == os.getpid()


def holder(path):
    """Diagnostics: current holder dict, or None if free."""
    pid, raw = _read(lock_path(path))
    if pid is None and raw is None:
        return None
    try:
        info = json.loads(raw) if raw else {}
    except (ValueError, TypeError):
        info = {}
    info.setdefault("pid", pid)
    from core.engine_lock import pid_alive  # noqa: PLC0415

    info["alive"] = pid_alive(info.get("pid"))
    return info


@contextlib.contextmanager
def edit_lock(path, wait: bool = False, timeout=None):
    """Hold `path` for the duration of the block.

        with edit_lock("decision/decision_engine.py"):
            ...

    Releases on exit, including on exception, because an edit that
    raised still left the file in some state and the next agent needs
    to be able to look at it.
    """
    acquire(path, wait=wait, timeout=timeout)
    try:
        yield lock_path(path)
    finally:
        release(path)


def active_locks() -> list:
    """Every lock currently on disk, with its liveness resolved."""
    out = []
    if not LOCK_DIR.is_dir():
        return out
    from core.engine_lock import pid_alive  # noqa: PLC0415

    for lock in sorted(LOCK_DIR.glob("*.json")):
        pid, raw = _read(lock)
        try:
            info = json.loads(raw) if raw else {}
        except (ValueError, TypeError):
            info = {}
        info.setdefault("pid", pid)
        info["alive"] = pid_alive(pid)
        info["lock_file"] = str(lock)
        out.append(info)
    return out


def stale_locks() -> list:
    """Locks whose holder is provably dead. Safe to clear."""
    return [entry for entry in active_locks() if not entry["alive"]]


def clear_stale() -> list:
    """Remove every dead holder's lock. Returns what was removed."""
    removed = []
    for entry in stale_locks():
        lock = Path(entry["lock_file"])
        with contextlib.suppress(OSError):
            lock.unlink()
            removed.append(entry.get("path"))
    return removed


def _main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m core.source_lock",
        description="Per-file write locks for concurrent agents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="list locks currently held")
    verify = sub.add_parser(
        "verify", help="parse-check the decision-relevant sources"
    )
    verify.add_argument(
        "--fix-stale", action="store_true",
        help="clear locks whose holder is dead before reporting",
    )
    # NOTE: there is deliberately NO `take`/`release` subcommand.
    #
    # A lock is only meaningful while its holder is ALIVE, so
    # `python -m core.source_lock take f.py` would claim the file and go
    # stale the instant the process exited -- every later agent would
    # take it over as stale, and the command would look like it worked.
    # That is a worse failure than the command not existing, because it
    # teaches an agent that locks are a no-op. Holding is a library
    # concern (`edit_lock`) where the process stays up for the duration
    # of the edit; clearing a dead holder is `verify --fix-stale`.

    args = parser.parse_args(argv)

    if args.command == "status":
        locks = active_locks()
        if not locks:
            print("[LOCKS] none held")
            return 0
        print(f"[LOCKS] {len(locks)} held")
        for entry in locks:
            state = "LIVE" if entry["alive"] else "STALE"
            print(
                f"  {state:5s} {entry.get('path') or '?'} "
                f"pid={entry.get('pid')} on {entry.get('host', '?')}"
            )
        return 0

    if args.command == "verify":
        if args.fix_stale:
            for path in clear_stale():
                print(f"[LOCKS] cleared stale lock on {path}")
        from core.syntax_verify import verify_sources  # noqa: PLC0415

        return verify_sources()

    return 2


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(_main())
