"""Run the round's backtest legs, one at a time, on this machine.

WHY SEQUENTIAL (measured 2026-10-02)
-----------------------------------
Parallel legs were the obvious win, and they are not available here:
this laptop reports **2.39 GB free**. A single backtest leg peaks well
above 1 GB (the 2026-09-24 round died at a 1.77 GB working set and was
killed at 95.9% memory). Two concurrent legs on 2.39 GB free is an OOM,
not a speedup. The round has always been serial-first for this reason,
and this script keeps that contract explicit rather than rediscovering
it every time someone tries to speed the round up.

It also now takes the machine-wide engine lock
(`core.engine_lock`). Before that, this script was the 2026-10-03
incident: `run_round.sh` had held `round.lock` since 19:57, this
script started anyway at 20:47, and two full engines shared a 4-core
laptop for 11h49m. The locked leg fell to 4.4% of one core and ran at
under a third of its own logged candle rate. One engine at a time is
the whole point; sequential legs inside it is the rest of it.

It runs the legs that can still produce trades. After the 2026-10-02
strategy cuts, SCALP is suspended on both symbols, so those four legs
return zero trades by construction - re-running them would burn ~3
hours to confirm arithmetic.

Usage:
    python -X utf8 -m tools.run_round_legs
    python -X utf8 -m tools.run_round_legs --include-scalp
    python -X utf8 -m tools.run_round_legs --wait   # queue, don't exit
"""

import argparse
import contextlib
import io
import json
import time
from pathlib import Path

from core.engine_lock import EngineBusy, engine_lock
from core.paths import DATA_DIR

LEGS = [
    ("BTCUSD", "SWING"),
    ("ETHUSD", "SWING"),
]


def run_leg(symbol, mode, balance=10000.0):
    """One leg, timing it and capturing the summary.

    Runs in-process rather than via subprocess so the launcher stays a
    single unit of memory: the whole point of this script is that only
    ONE leg is ever resident.
    """
    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_runner import BacktestRunner
    from core.quiet import quiet_backtest
    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=symbol, resolution="1m")
    if not candles:
        return {"symbol": symbol, "mode": mode, "error": "no candles"}

    started = time.perf_counter()
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        with quiet_backtest():
            result = BacktestRunner(AnalysisService()).engine.run(
                candles=candles,
                balance=balance,
                symbol=symbol,
                trade_mode=mode,
            )
    elapsed = time.perf_counter() - started
    # Per-leg speed, so a slow round can be diagnosed from its own log
    # without attaching a profiler -- and, more importantly, so a
    # STARVED leg can be told apart from a SLOW one.
    #
    # The engine is single-threaded and CPU-bound. Alone, cpu_seconds
    # tracks wall_seconds to within a few percent. When something else
    # on the box wants a core, wall time balloons while cpu time does
    # not: the 2026-10-03 BTC SWING leg ran 39,887s against the
    # ~1,949s the same code takes on ETH SWING, and the only evidence
    # in the log was a wall clock with nothing to compare it to.
    cpu = float(result.get("cpu_seconds") or 0.0)
    per_candle_ms = 1000.0 * elapsed / max(len(candles), 1)
    cpu_pct = 100.0 * cpu / elapsed if elapsed > 0 else 0.0
    starved_chunks = int(result.get("starved_chunks") or 0)
    starved_seconds = float(result.get("starved_seconds") or 0.0)

    trades = result.get("completed_trades") or []
    wins = [t for t in trades if float(t.get("pnl") or 0.0) > 0]
    gross_win = sum(float(t.get("pnl") or 0.0) for t in wins)
    gross_loss = abs(
        sum(float(t.get("pnl") or 0.0) for t in trades if float(t.get("pnl") or 0.0) <= 0)
    )
    return {
        "symbol": symbol,
        "mode": mode,
        "candles": len(candles),
        "trades": len(trades),
        "win_rate": None if not trades else round(100.0 * len(wins) / len(trades), 2),
        "profit_factor": None if gross_loss <= 0 else round(gross_win / gross_loss, 4),
        "net_pnl": round(sum(float(t.get("pnl") or 0.0) for t in trades), 6),
        "seconds": round(elapsed, 1),
        "cpu_seconds": round(cpu, 1),
        "ms_per_candle": round(per_candle_ms, 3),
        "cpu_percent": round(cpu_pct, 1),
        "starved_chunks": starved_chunks,
        "starved_seconds": round(starved_seconds, 1),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--include-scalp", action="store_true")
    # Single-leg mode: tools/parallel_round.py spawns one PROCESS per leg
    # so a leg that allocates badly is killed by the OS without taking the
    # round with it, and so each leg's memory can be capped individually.
    parser.add_argument("--symbol", default="", help="run only this symbol")
    parser.add_argument("--mode", default="", help="run only this mode")
    parser.add_argument("--out", default=str(DATA_DIR / "backtests" / "clean_baseline.json"))
    # --wait: the continuous runner should QUEUE behind a running
    # round, not exit. Default is fail-fast so a manual kick reports
    # the conflict instead of silently sitting there for hours.
    parser.add_argument("--wait", action="store_true",
                        help="block until the engine is free instead of exiting")
    args = parser.parse_args(argv)

    legs = list(LEGS)
    if args.include_scalp:
        legs = [("BTCUSD", "SCALP"), ("ETHUSD", "SCALP")] + legs
    if args.symbol or args.mode:
        legs = [
            (symbol, mode)
            for symbol, mode in legs
            if (not args.symbol or symbol == args.symbol)
            and (not args.mode or mode == args.mode)
        ] or [((args.symbol, args.mode))]
        if len(legs) != 1:
            print(f"no leg matches {args.symbol or '*'}/{args.mode or '*'}")
            return 1

    print("=" * 68)
    print("CLEAN BASELINE ROUND (serial: 2.39 GB free, parallel would OOM)")
    print("=" * 68)

    out = Path(args.out)

    # The admission gate. Taken BEFORE any candle is loaded, because
    # loading 136k candles to discover the machine is busy is exactly
    # the waste this prevents.
    with engine_lock(wait=args.wait) as acquired:
        if not acquired:
            print(
                "ENGINE BUSY: another backtest engine is already running.\n"
                "Refusing to start a second one -- on 4 cores with ~1 GB\n"
                "free RAM two engines are ~3x slower than one, and the\n"
                "2026-10-03 incident cost 11h49m of a single leg this way.\n"
                "Re-run with --wait to queue behind it instead."
            )
            return 75
        return _run_all(legs, out)


def _run_all(legs, out):
    results = []
    out.parent.mkdir(parents=True, exist_ok=True)

    def flush():
        # Written after EVERY leg, not once at the end. A four-leg round
        # is hours of compute on a machine that has already lost a round
        # to an OOM kill; a result that only exists in RAM when the last
        # leg finishes is a result that a crash erases.
        out.write_text(json.dumps(results, indent=2), encoding="utf-8")

    for symbol, mode in legs:
        print(f"[{symbol} {mode}] starting ...", flush=True)
        try:
            row = run_leg(symbol, mode)
        except Exception as error:  # noqa: BLE001 - one bad leg must not stop the round
            row = {"symbol": symbol, "mode": mode, "error": str(error)}
        results.append(row)
        flush()
        if "error" in row:
            print(f"[{symbol} {mode}] ERROR: {row['error']}", flush=True)
        else:
            print(
                f"[{symbol} {mode}] {row['trades']:4d} trades  "
                f"WR {row['win_rate']}  PF {row['profit_factor']}  "
                f"net {row['net_pnl']}  ({row['seconds']:.0f}s)",
                flush=True,
            )
            # The speed line. Deliberately adjacent to the results line
            # so "why was this round slow" is answered by reading two
            # lines, not by opening a profiler hours later.
            verdict = "STARVED" if row["starved_chunks"] else "ok"
            print(
                f"[{symbol} {mode}] speed {row['ms_per_candle']:.2f} ms/candle  "
                f"cpu {row['cpu_seconds']:.0f}s of {row['seconds']:.0f}s "
                f"({row['cpu_percent']:.0f}%)  "
                f"lost {row['starved_seconds']:.0f}s in "
                f"{row['starved_chunks']} chunk(s)  [{verdict}]",
                flush=True,
            )
            if row["starved_chunks"]:
                print(
                    f"[{symbol} {mode}] this leg was a passenger: another "
                    f"process took the CPU for {row['starved_seconds']:.0f}s "
                    f"of it. One engine at a time on this box.",
                    flush=True,
                )

    print("\n=== ROUND SPEED SUMMARY ===")
    print(f"{'leg':18} {'ms/candle':>10} {'cpu s':>9} {'wall s':>9} {'cpu%':>6} {'verdict':>9}")
    total_lost = 0.0
    for row in results:
        if "error" in row:
            continue
        total_lost += row["starved_seconds"]
        print(
            f"{row['symbol'] + ' ' + row['mode']:18} "
            f"{row['ms_per_candle']:10.2f} {row['cpu_seconds']:9.0f} "
            f"{row['seconds']:9.0f} {row['cpu_percent']:6.0f} "
            f"{('STARVED' if row['starved_chunks'] else 'ok'):>9}"
        )
    if total_lost > 0:
        print(
            f"\n{total_lost:.0f}s of this round went to other processes. "
            f"An uncontended leg measures 80-86% cpu on this box, not "
            f"100% -- GC, logging and page faults take the rest. Anything "
            f"below that had the machine to itself."
        )

    flush()
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
