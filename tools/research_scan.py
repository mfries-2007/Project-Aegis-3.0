"""Fee-free research scan: how many samples does a full archive yield?

The live-shaped funnel returns ~18 trades per 94 days because the
fee wall refuses ~99% of candidates before they can be studied. This
runs the SAME engine in research mode -- same strategies, same gates,
same geometry -- but records candidates instead of trading them, so
nothing is opened and nothing is charged.

That makes the distinction the current data cannot make: whether a
strategy has NO edge, or an edge too small to survive fees. A
candidate that hits its stop before its target is a loser regardless
of what the fee is, and only this scan can tell you that.

Usage:
    python -X utf8 -m tools.research_scan --symbol BTCUSD --mode SWING
    python -X utf8 -m tools.research_scan --candles 20000   # bounded
"""

import argparse
import json

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.research_recorder import ResearchRecorder
from core.quiet import quiet_backtest
from decision import research_hook
from market_data.candle_service import CandleService


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--candles", type=int, default=0,
                        help="0 = whole archive")
    parser.add_argument("--horizon", type=int, default=720)
    parser.add_argument("--write", action="store_true",
                        help="write the labelled corpus for this symbol/mode")
    parser.add_argument("--append", action="store_true",
                        help="append to the corpus instead of replacing it")
    args = parser.parse_args(argv)

    archive = CandleService().load(symbol=args.symbol, resolution="1m")
    if not archive:
        print(f"no archive for {args.symbol}")
        return 1
    if args.candles:
        archive = archive[-args.candles:]
    print(f"{args.symbol} {args.mode}: {len(archive):,} candles")

    # Per-symbol/mode file, so each symbol's corpus is kept rather
    # than the newest scan overwriting the last.
    recorder = ResearchRecorder(archive, horizon=args.horizon,
                                symbol=args.symbol, trade_mode=args.mode,
                                append=args.append)

    # Install the decision-layer hook. This is what actually collects
    # candidates: the engine-level `research=` argument only sees
    # decisions that already cleared the fee wall, which measured 0
    # candidates on 12,000 candles.
    previous = research_hook.set_recorder(recorder)
    try:
        # balance=0: nothing may be sized, and the seam capture
        # short-circuits before any position is created.
        with quiet_backtest():
            BacktestRunner(AnalysisService()).engine.run(
                candles=archive, balance=0.0, symbol=args.symbol,
                trade_mode=args.mode, research=recorder)
    finally:
        # Always restore: leaving a recorder installed would make
        # every later run, including live paths, capture candidates.
        research_hook.set_recorder(previous)

    rows = recorder.collect()
    report = recorder.report(rows)
    print()
    print("=" * 70)
    print("FEE-FREE RESEARCH SCAN")
    print("=" * 70)
    print(f"  candles walked     {len(archive):>10,}")
    print(f"  candidates         {report['candidates']:>10,}")
    print(f"  hit target         {report['targets']:>10,}")
    print(f"  hit stop           {report['stops']:>10,}")
    print(f"  unresolved         {report['unresolved']:>10,}")
    print(f"  win rate           {report.get('win_rate', 0) * 100:>9.1f}%")
    print("-" * 70)
    print("  per strategy (fee-free win rate = does the signal have edge?):")
    for name, stats in sorted(report.get("by_strategy", {}).items(),
                              key=lambda kv: -kv[1]["n"]):
        print(f"    {name[:26]:<26} n={stats['n']:>5}  "
              f"WR {stats['wr'] * 100:>5.1f}%")

    if args.write:
        path = recorder.write(rows)
        print(f"\n  wrote {path}")

    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())