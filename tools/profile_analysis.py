"""Profiling harness for AnalysisService.analyze().

Usage:
    # From within the running application (e.g., triggered by a debug action):
    from tools.profile_analysis import profile_analyze
    stats = profile_analyze(service, candles, symbol="BTCUSD")

    # Standalone cProfile of candle-processing hot paths:
    python -m tools.profile_analysis

This module uses stdlib cProfile which works on all Python versions.
For Pylance sys.monitoring-based tracing (Python 3.12+), use the
Pylance profiling tools directly on a running process:

    pylancePythonProfiling startTracing mode=attach pid=<app_pid>

For Pylance Tachyon CPU profiling, Python 3.15+ is required.
"""

from __future__ import annotations

import cProfile
import io
import logging
import pstats
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def profile_analyze(
    service: Any,
    candles: list[dict],
    balance: float | None = None,
    position: dict | None = None,
    timeframe: str = "1m",
    symbol: str | None = None,
    higher_timeframes: list[str] | None = None,
    trade_mode: str = "SCALP",
    backtest: bool = True,
    sort_by: str = "cumulative",
    top_n: int = 30,
    output_file: str | None = None,
) -> dict[str, Any]:
    """Profile a single call to AnalysisService.analyze().

    Args:
        service: An initialized AnalysisService instance.
        candles: List of candle dicts to analyze.
        balance: Optional account balance.
        position: Optional current position dict.
        timeframe: Resolution string (default "1m").
        symbol: Trading pair symbol.
        higher_timeframes: Additional timeframes for MTF analysis.
        trade_mode: Trade mode string.
        backtest: Set True to skip live trade recovery path.
        sort_by: pstats sort key ("cumulative", "tottime", "calls").
        top_n: Number of top functions to include in summary.
        output_file: Optional path to write full profile stats.

    Returns:
        Dict with "result" (analyze return value), "summary" (top N
        functions as text), and "stats_path" if output_file was given.
    """
    profiler = cProfile.Profile()

    profiler.enable()
    result = service.analyze(
        candles=candles,
        balance=balance,
        position=position,
        timeframe=timeframe,
        symbol=symbol,
        higher_timeframes=higher_timeframes,
        trade_mode=trade_mode,
        backtest=backtest,
    )
    profiler.disable()

    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.sort_stats(sort_by)
    stats.print_stats(top_n)
    summary = stream.getvalue()

    logger.info("Profile summary (top %d by %s):\n%s", top_n, sort_by, summary)

    response: dict[str, Any] = {
        "result": result,
        "summary": summary,
    }

    if output_file:
        out_path = Path(output_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        stats.dump_stats(str(out_path))
        response["stats_path"] = str(out_path)
        logger.info("Full profile written to %s", out_path)

    return response


def profile_candle_sorting(iterations: int = 10000, candle_count: int = 500) -> str:
    """Standalone micro-benchmark for candle sorting overhead.

    This isolates the sorted() call that analyze() performs on every
    invocation, measuring its cost independent of the full pipeline.
    """
    import random

    candles = [
        {"time": i, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1.0}
        for i in range(candle_count)
    ]
    random.shuffle(candles)

    profiler = cProfile.Profile()
    profiler.enable()
    for _ in range(iterations):
        sorted(candles, key=lambda c: c["time"])
    profiler.disable()

    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.sort_stats("cumulative")
    stats.print_stats(10)
    return stream.getvalue()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    print("=" * 70)
    print("Candle Sorting Micro-Benchmark (10000 iterations, 500 candles)")
    print("=" * 70)
    print(profile_candle_sorting())
    print()
    print("To profile the full analyze() pipeline, import profile_analyze()")
    print("and call it with an initialized AnalysisService from the running app.")
    print()
    print("For Pylance tracing on a live process:")
    print("  pylancePythonProfiling startTracing mode=attach pid=<pid>")
