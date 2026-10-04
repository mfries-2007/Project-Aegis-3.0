"""
Stdout suppression for backtest runs.

The GUI prints per-analysis diagnostics (regime, indicators, confidence
debug, ...) on every decision call. During a backtest that fires once per
candle, so an 80k-candle run produced tens of MB of output while the
useful report is only a few KB. The suppression discards those writes
outright (NullStream) instead of buffering them.

Backtest runners wrap execution in ``quiet_backtest()``: the launcher's
curated report still prints (it runs outside the wrapper). Set
AEGIS_BACKTEST_QUIET=0 for a verbatim console run.
"""

import contextlib
import os
import sys


class NullStream:
    """Discards writes without keeping them.

    The wrapper used to install an ``io.StringIO`` here, and nothing ever
    read it — so a 93k-candle run accumulated every per-candle diagnostic
    line in memory for the whole run (hundreds of MB, on top of the
    engine's own retention; the 2026-09-24 round's working set reached
    1.77 GB and died at 95.9%). A sink that keeps nothing is what the
    call site always meant.
    """

    def write(self, text):
        return len(text)

    def writelines(self, lines):
        for _ in lines:
            pass

    def flush(self):
        pass

    def isatty(self):
        return False

    def fileno(self):  # pragma: no cover - callers must not depend on it
        raise OSError("quiet_backtest() stdout has no fileno")


_NULL_STREAM = NullStream()


def backtest_quiet() -> bool:
    """True unless the user explicitly asked for a loud run."""
    return os.environ.get("AEGIS_BACKTEST_QUIET", "1") == "1"


@contextlib.contextmanager
def quiet_backtest(enabled=None):
    """Suppress stdout inside the context when quiet mode is active,
    and switch the indicator engine to the numpy kernel (numerically
    identical, several times faster in the per-candle hot loop; the
    live app keeps the pandas engine untouched)."""
    if enabled is None:
        enabled = backtest_quiet()
    if not enabled:
        yield
        return
    stdout = sys.stdout
    sys.stdout = _NULL_STREAM
    swapped = _swap_indicator_engine(numpy=True)
    # The debug gate must ALSO go quiet (2026-10-02): NullStream already
    # discards every write, but the engines still built and formatted
    # ~548k debug lines per 6k-candle BTC SWING slice (8.4s of print +
    # 8.5s of debug_gate.emit in the profile) purely to write them into
    # a sink that keeps nothing. Flipping debug_enabled(backtest=True)
    # to False inside quiet mode makes those call sites no-ops. The
    # launcher's own report prints OUTSIDE this wrapper, so the round
    # log keeps every byte it had.
    from decision import debug_gate

    previous_debug = os.environ.get("AEGIS_QUIET")
    os.environ["AEGIS_QUIET"] = "1"
    try:
        yield
    finally:
        if previous_debug is None:
            os.environ.pop("AEGIS_QUIET", None)
        else:
            os.environ["AEGIS_QUIET"] = previous_debug
        sys.stdout = stdout
        if swapped:
            _swap_indicator_engine(numpy=False)


def _swap_indicator_engine(numpy=True):
    """Point the AnalysisService indicator engine at the numpy kernel
    (or restore pandas). Returns True if a swap happened."""
    try:
        from indicators import numpy_engine
        from indicators.indicator_engine import IndicatorEngine

        if numpy:
            if getattr(IndicatorEngine, "_numpy_swapped", False):
                return False
            IndicatorEngine._pandas_calculate = IndicatorEngine.calculate
            IndicatorEngine.calculate = (
                lambda self, candles: numpy_engine.calculate(candles)
            )
            IndicatorEngine._numpy_swapped = True
            return True
        if getattr(IndicatorEngine, "_numpy_swapped", False):
            IndicatorEngine.calculate = IndicatorEngine._pandas_calculate
            del IndicatorEngine._pandas_calculate
            IndicatorEngine._numpy_swapped = False
        return False
    except Exception:  # noqa: BLE001 - never break a run over the swap
        return False
