"""CLI front-end for the backtest engine lock.

WHY A CLI
---------
`backtest_output/run_round.sh` is bash and already owns a pid lock
(`round.lock`). But that lock only ever guarded run_round.sh itself.
The 2026-10-03 incident was `tools/run_round_legs.py` -- a Python
tool -- starting a second engine 1h54m into a locked round, because
nothing in Python knew the shell lock existed.

Rather than reimplement the lock in bash (two implementations drift),
the shell asks Python to hold the SAME lock the Python side uses. One
implementation, two callers:

    python -m tools.engine_lock_cli acquire     # exits 75 if busy
    python -m tools.engine_lock_cli release
    python -m tools.engine_lock_cli status

EXIT CODES
----------
    0  acquired / released / status printed
    75  busy -- the shell treats this as "another round is running"
        and exits cleanly. 75 is EX_TEMPFAIL, chosen because it is
        distinct from the 1 that run_round.sh already uses for real
        errors, so "busy" never masquerades as "failed".

Usage in run_round.sh:

    "$PY" -m tools.engine_lock_cli acquire
    if [ $? -eq 75 ]; then note "round SKIPPED: engine busy"; exit 0; fi
    trap '"$PY" -m tools.engine_lock_cli release' EXIT
"""

import sys

from core.engine_lock import LOCK_PATH, EngineBusy, acquire, holder, release

EXIT_BUSY = 75


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    action = argv[0] if argv else "status"

    if action == "acquire":
        try:
            acquire()
        except EngineBusy as exc:
            print(f"engine busy: {exc}")
            return EXIT_BUSY
        print(f"engine lock held: {LOCK_PATH}")
        return 0

    if action == "release":
        print("released" if release() else "not held by this process")
        return 0

    if action == "status":
        info = holder()
        if info is None:
            print(f"engine lock FREE ({LOCK_PATH})")
            return 0
        state = "ALIVE" if info.get("alive") else "dead (stale lock)"
        print(f"engine lock HELD by pid {info.get('pid')} [{state}] "
              f"since {info.get('acquired_iso', '?')} on "
              f"{info.get('host', '?')}")
        return 0

    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
