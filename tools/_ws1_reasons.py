"""WS1 ATTRIBUTION — why do valid strategy signals never become candidates?

Established 2026-10-10 by the paired diagnoses:
  - tools.valid_gate_diagnosis: strategy layer DOES fire
    (SOL|SCALP valid_survived 2.4%, BTC|SWING 1.8% of signals)
  - tools.execution_ready_diagnosis: 0/725 ticks reach a valid candidate

So ~100% of attrition sits in the CANDIDATE layer (trade_candidate.py:
`valid = len(reasons) == 0`). This tool counts `trade_candidate.reasons`
across the same tick loop to name the exact gate(s), per cell.

Usage:
    python -X utf8 -m tools._ws1_reasons --symbol SOLUSD --mode SCALP
"""
import argparse
import collections
import contextlib
import io
import os
import time

os.environ["AEGIS_QUIET"] = "1"

from config.strategy_config import normalize_symbol  # noqa: E402
from tools import diagnosis_context


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="SOLUSD")
    parser.add_argument("--mode", default="SCALP")
    parser.add_argument("--candles", type=int, default=3000)
    parser.add_argument("--stride", type=int, default=8)
    parser.add_argument("--balance", type=float, default=0.40)
    args = parser.parse_args()

    symbol = normalize_symbol(args.symbol)

    from app.services.analysis_service import AnalysisService
    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=symbol, resolution="1m")
    if not candles:
        print("no candles for", symbol)
        return 1
    candles = candles[-args.candles:]

    analysis_service = AnalysisService()

    # PRODUCTION PARITY (2026-10-17): the real callers pass
    # higher_timeframes and this tool did not, which pinned MTF
    # false on every tick. tools/diagnosis_context.py carries
    # the measurement that exposed it.
    archives = diagnosis_context.load_archives(CandleService(), symbol)
    geometry_reasons = collections.Counter()
    nodir_reasons = collections.Counter()
    sides = collections.Counter()
    confidences = []
    valid_count = 0
    ticks = 0

    started = time.perf_counter()
    for index in range(100, len(candles), args.stride):
        window = candles[max(0, index + 1 - 1500): index + 1]
        if len(window) < 100:
            continue
        higher = diagnosis_context.summaries(
            analysis_service, symbol, archives,
            int(window[-1].get("time") or 0),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            bundle = analysis_service.analyze(
                window,
                balance=args.balance,
                symbol=symbol,
                trade_mode=args.mode,
                backtest=True,  # never reaches the order path
                timeframe="1m",
                higher_timeframes=higher,
            )
        candidate = (
            (bundle.get("decision") or {}).get("trade_candidate") or {}
        )
        ticks += 1
        if not candidate:
            # No candidate dict at all means no strategy direction, so it
            # belongs with the other direction-less ticks. `reasons` does
            # not exist here -- the two populations this tool reports are
            # geometry_reasons and nodir_reasons, and this is the second.
            nodir_reasons["<no candidate dict at all>"] += 1
            continue
        if candidate.get("valid"):
            valid_count += 1
            sides[str(candidate.get("side"))] += 1
            confidences.append(candidate.get("confidence"))
            continue
        # Segment: ticks WITH a strategy direction+geometry are the ones
        # that died INSIDE the candidate layer; the rest never had a
        # signal (strategy_no_setup territory, counted separately so the
        # two populations cannot blur together).
        had_geometry = candidate.get("side") in ("BUY", "SELL")
        target = geometry_reasons if had_geometry else nodir_reasons
        for reason in candidate.get("reasons") or ["<empty reasons>"]:
            text = str(reason)
            # Bucket the per-value confidence lines into one bucket;
            # the value spread is noise, the gate is the signal.
            if text.startswith("confidence below minimum"):
                text = "confidence below minimum"
            target[text[:100]] += 1

    elapsed = time.perf_counter() - started
    print(f"CANDIDATE-LAYER REASONS — {symbol} {args.mode} "
          f"(balance {args.balance})")
    print(f"{ticks} ticks in {elapsed:.1f}s   valid candidates: {valid_count}")
    print("--- WITH strategy direction/geometry (died INSIDE candidate) ---")
    for reason, count in geometry_reasons.most_common(20):
        print(f"  {count:5d} x {reason}")
    if not geometry_reasons:
        print("  (none — every tick lacked a strategy direction)")
    print("--- NO strategy direction (strategy_no_setup) ---")
    for reason, count in nodir_reasons.most_common(10):
        print(f"  {count:5d} x {reason}")
    if confidences:
        confidences.sort()
        median = confidences[len(confidences) // 2]
        print(f"--- valid sides: {dict(sides)}   "
              f"median confidence {median} ---")


if __name__ == "__main__":
    raise SystemExit(main())
