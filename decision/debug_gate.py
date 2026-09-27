"""Shared debug-print gate for AEGIS engines (decision + strategy layers).

The engines print large analysis blocks (DIRECTIONAL GATE, CONFIDENCE
DEBUG, STRATEGY ANALYSIS, ...) on every tick. In the always-on scanner
that is 2 pairs x a 30s tick = thousands of blocks per day: a 26 MB
stdout log by 13:00. The backtest round logs WANT that verbosity (the
round .txt files are the evidence trail the verdicts read), so the
default flips on whether the process is in backtest mode:

- backtest=True call sites: prints stay ON unless AEGIS_QUIET=1
- everything else (live app, tests): prints OFF unless AEGIS_DEBUG=1

One owner: debug_enabled(). Each engine module imports and wraps its
existing print blocks in `if debug_enabled():` — no behavior change
behind the flag, no logging framework migration.
"""

import os
import sys


def debug_enabled(backtest=False):
    """True when debug prints should emit for this context."""
    if os.environ.get("AEGIS_DEBUG", "").strip().lower() in ("1", "true", "yes"):
        return True
    if os.environ.get("AEGIS_QUIET", "").strip().lower() in ("1", "true", "yes"):
        return False
    return bool(backtest)


def emit(*args, **kwargs):
    """print() that vanishes silently when stdout is closed (pythonw)."""
    try:
        print(*args, **kwargs)
    except (OSError, ValueError):
        pass


def _noop(*args, **kwargs):
    return None


def maybe_print(enabled):
    """Return the print function for this context: real print when
    enabled, a no-op otherwise. Keeps call sites one line:
        p = maybe_print(debug_enabled(backtest)); p("...", x)
    """
    return emit if enabled else _noop


def stdout_alive():
    """True when sys.stdout is writable (pythonw.exe has no console)."""
    try:
        sys.stdout.fileno()
        return True
    except (AttributeError, OSError, ValueError):
        return False
