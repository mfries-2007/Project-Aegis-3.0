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
    """Census every strategy over the last `last` candles.

    NEVER RAISES ON A BAD CANDLE — but a run where EVERY candle failed is
    a broken tool, not an empty market, and this exits non-zero rather
    than reporting "no strategy fires". See the hook below for the bug
    that made this necessary (2026-10-04).
    """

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

    # SIGNATURE MUST TRACK THE REAL ONE (2026-10-04).
    # StrategyEngine.evaluate is `evaluate(self, analysis, symbol=None)`;
    # decision_engine.decide() calls it with `symbol=` as a keyword. An
    # earlier version of this hook was `wrapped(engine_self, payload)`,
    # which raised TypeError on EVERY call — and the bare `except` below
    # swallowed all 1500 of them, so the tool printed an empty census and
    # exited 0. That is the round-8 failure mode exactly: a broken
    # diagnostic reporting "no strategies fired".
    #
    # `*args, **kwargs` rather than a hand-copied signature, because the
    # point of this hook is to be the thing that can never drift out of
    # date the way a copied parameter list did.
    def wrapped(engine_self, *args, **kwargs):
        results = original(engine_self, *args, **kwargs)
        for row in results.get("strategies") or []:
            bucket = census[row.get("strategy", "?")]
            if row.get("valid"):
                bucket["valid"] += 1
            else:
                bucket["invalid"] += 1
                bucket["reasons"][str(row.get("reason", ""))[:REASON_WIDTH]] += 1
        return results

    StrategyEngine.evaluate = wrapped
    first_error = None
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
                except Exception as exc:  # noqa: BLE001 - a bad candle must
                    # not kill the census, but it MUST NOT be silently
                    # counted either: that is what made this tool lie.
                    analysis_errors += 1
                    if first_error is None:
                        first_error = (i + 1, exc)
    finally:
        StrategyEngine.evaluate = original

    # A census in which every window failed is not a census. Refusing to
    # return one is the whole fix: an empty table read as "no strategy
    # fires", which is how a wiring bug gets reported as a market fact.
    if analysis_errors == len(slice_):
        detail = ""
        if first_error is not None:
            window, exc = first_error
            detail = (f"\n  first failure at window size {window}: "
                      f"{type(exc).__name__}: {exc}")
        raise SystemExit(
            f"probe produced NO usable results: all {analysis_errors} "
            f"analyze() calls failed. This is a tool or engine fault, "
            f"NOT evidence that strategies do not fire.{detail}"
        )
    if analysis_errors:
        window, exc = first_error
        print(f"WARNING: {analysis_errors}/{len(slice_)} analyze() calls "
              f"failed; first at window {window}: "
              f"{type(exc).__name__}: {exc}")
        print("         the census below is partial — read the counts as "
              "a lower bound.")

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
