"""Per-strategy census probe — how often does each strategy fire, and why not?

The pre-registered gates (decision/strategy_gates.py) verdict on CLOSED
TRADES; this tool answers the earlier question they cannot: on a candle
window, how often does each strategy even produce a candidate, and which
reasons block the rest? It separates *never fires* (detector/score gates)
from *fires but declines* (fee wall, regime gate, confidence gate) — the
diagnosis layer for "this strategy never trades".

Research-only. Walks a slice of the real candle archive through the real
AnalysisService (the same analyze() path the backtest engine uses) and
hooks StrategyEngine.evaluate to census every normalized per-strategy
result. Nothing is written to the trade or learning stores.

Usage:
    python -m tools.strategy_probe --symbol BTCUSD --last 1500 --mode SCALP
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import io

from app.services.analysis_service import AnalysisService
from market_data.candle_service import CandleService
from strategy.strategy_engine import StrategyEngine

REASON_WIDTH = 70


def _empty_bucket():
    return {"valid": 0, "invalid": 0, "reasons": collections.Counter()}


def run_census(symbol, last, mode, resolution="1m"):
    """Census every strategy over the last `last` candles. Never raises."""
    candle_service = CandleService()
    candles = candle_service.load(symbol=symbol, resolution=resolution)
    if not candles:
        raise SystemExit(f"no candles for {symbol} {resolution}")

    slice_ = candles[-last:]
    print(f"Probing {symbol} {mode}: {len(slice_)} candles "
          f"({resolution}, archive {len(candles)})")

    analysis_service = AnalysisService()
    census = collections.defaultdict(_empty_bucket)
    analysis_errors = 0

    original = StrategyEngine.evaluate

    def wrapped(engine_self, payload):
        results = original(engine_self, payload)
        for row in results.get("strategies") or []:
            bucket = census[row.get("strategy", "?")]
            if row.get("valid"):
                bucket["valid"] += 1
            else:
                bucket["invalid"] += 1
                bucket["reasons"][str(row.get("reason", ""))[:REASON_WIDTH]] += 1
        return results

    StrategyEngine.evaluate = wrapped
    try:
        sink = io.StringIO()
        with contextlib.redirect_stdout(sink):
            for i in range(len(slice_)):
                window = slice_[: i + 1]
                try:
                    analysis_service.analyze(
                        candles=window,
                        balance=100.0,  # downstream risk layer requires it
                        backtest=True,
                        trade_mode=mode,
                        symbol=symbol,
                    )
                except Exception:  # noqa: BLE001 - a bad candle must not kill the census
                    analysis_errors += 1
    finally:
        StrategyEngine.evaluate = original

    return census, analysis_errors


def print_census(census, total, analysis_errors):
    print()
    print("========== STRATEGY CENSUS ==========")
    print(f"{'strategy':<22} {'valid':>6} {'invalid':>8} {'fire %':>7}")
    ranked = sorted(
        census.items(), key=lambda item: item[1]["valid"], reverse=True
    )
    for name, bucket in ranked:
        total_rows = bucket["valid"] + bucket["invalid"]
        fire = 100.0 * bucket["valid"] / total if total else 0.0
        print(f"{name:<22} {bucket['valid']:>6} {bucket['invalid']:>8} {fire:>6.1f}%")
        for reason, count in bucket["reasons"].most_common(4):
            print(f"    {count:>6}  {reason}")
    if analysis_errors:
        print(f"analyze() errors swallowed: {analysis_errors}")
    print("=====================================")


def main():
    parser = argparse.ArgumentParser(
        description="Per-strategy census over a candle slice."
    )
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--last", type=int, default=1500,
                        help="candles to walk (default 1500)")
    parser.add_argument("--mode", default="SCALP", choices=["SCALP", "SWING"])
    parser.add_argument("--resolution", default="1m")
    args = parser.parse_args()

    census, analysis_errors = run_census(
        args.symbol, args.last, args.mode, args.resolution
    )
    print_census(census, args.last, analysis_errors)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
