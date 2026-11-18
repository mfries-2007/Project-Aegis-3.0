"""Print a warning only when the state behind it changes.

WHY THIS EXISTS (2026-11-14)
----------------------------
The demo recorder and the demo automation both retry an exchange call on
every tick. With credentials absent, each retry raises the same
RuntimeError and each one printed a line: measured 68 identical
`[DEMO RECORDER] fills read:` and 68 `[DEMO AUTOMATION] Testnet
credentials missing:` lines per 2.5 minutes. After the per-tick debug
dumps were gated this was the top remaining source of log noise.

Suppressing the repeats must not hide a RECOVERY. If credentials come
back and later disappear again, the warning has to reappear — otherwise
the log would say "missing" forever, or never again. So callers report
both outcomes:

    warn("demo:fills-read", str(error), "[DEMO RECORDER] fills read:", error)
    ...
    recovered("demo:fills-read")        # the call worked this time

Only a CHANGE of recorded state prints. A change of message also prints
(a different error is a different state), so nothing is silently swallowed
except an exact repeat of the same failure.

State is per process, so a restart reprints the current condition once —
which is the "once per boot" behaviour wanted for a background service.
"""

from __future__ import annotations

OK = "ok"

_STATE: dict[str, str] = {}


def warn(key: str, state: str, *parts) -> bool:
    """Print unless `state` is the last one recorded for `key`."""
    if _STATE.get(key) == state:
        return False
    _STATE[key] = state
    try:
        print(*parts)
    except (OSError, ValueError):
        pass                      # pythonw with stdout closed
    return True


def recovered(key: str) -> None:
    """Record that `key` worked, so its next failure prints again."""
    _STATE[key] = OK


def reset() -> None:
    """Forget every recorded state (tests, and any explicit resync)."""
    _STATE.clear()
