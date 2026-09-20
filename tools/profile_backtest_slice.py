"""Profile a short backtest slice with cProfile to find the real hot spots.

Usage: python -m tools.profile_backtest_slice --candles 1500 --symbol ETHUSD

RAM discipline: small slices only while a round is in flight.
"""

import argparse
import cProfile
import io
import pstats
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candles", type=int, default=1500)
    parser.add_argument("--symbol", default="ETHUSD")
    parser.add_argument("--mode", default="SWING")
    args = parser.parse_args()

    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_runner import BacktestRunner
    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print("no candles")
        return 1
    candles = candles[-args.candles :]
    print(
        f"Profiling {args.symbol} {args.mode} on {len(candles)} candles..."
    )

    analysis = AnalysisService()
    runner = BacktestRunner(analysis)

    started = time.perf_counter()
    profiler = cProfile.Profile()
    profiler.enable()
    runner.run(
        candles=candles,
        balance=50,
        symbol=args.symbol,
        trade_mode=args.mode,
    )
    profiler.disable()
    elapsed = time.perf_counter() - started

    per_candle_ms = elapsed / len(candles) * 1000
    projected_86k_min = per_candle_ms * 86000 / 1000 / 60
    print(
        f"\nElapsed: {elapsed:.1f}s | {per_candle_ms:.1f} ms/candle | "
        f"projected 86k-candle run: {projected_86k_min:.0f} min"
    )

    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.sort_stats("cumulative")
    stats.print_stats(28)
    print(stream.getvalue())

    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.sort_stats("tottime")
    stats.print_stats(28)
    print("=== TOP BY SELF-TIME (where to optimize first) ===")
    print(stream.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main())
