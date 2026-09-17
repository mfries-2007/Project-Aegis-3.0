"""
Stdout suppression for backtest runs.

The GUI prints per-analysis diagnostics (regime, indicators, confidence
debug, ...) on every decision call. During a backtest that fires once per
candle, so an 80k-candle run produced tens of MB of captured stdout while
the useful report is only a few KB.

Backtest runners wrap execution in ``quiet_backtest()``: the launcher's
curated report still prints (it runs outside the wrapper). Set
AEGIS_BACKTEST_QUIET=0 for a verbatim console run.
"""

import contextlib
import io
import os
import sys


def backtest_quiet() -> bool:
    """True unless the user explicitly asked for a loud run."""
    return os.environ.get("AEGIS_BACKTEST_QUIET", "1") == "1"


@contextlib.contextmanager
def quiet_backtest(enabled=None):
    """Suppress stdout inside the context when quiet mode is active."""
    if enabled is None:
        enabled = backtest_quiet()
    if not enabled:
        yield
        return
    stdout = sys.stdout
    sys.stdout = io.StringIO()
    try:
        yield
    finally:
        sys.stdout = stdout
