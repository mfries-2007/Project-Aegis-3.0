"""Measure the engine's real throughput curve, not a single point.

WHY NOT JUST RUN ONE BIG LEG
---------------------------
`tools/bench_backtest_slice` printed a full decision block per candle.
At 136k candles that is 334 MB of stdout -- measured, not guessed: the
process burned 0.0 CPU seconds while writing it. Timing a leg with
that tool measures the diagnostic, not the engine. This one prints a
few numbers.

Both tools used to reach the engine by calling `runner.engine.run()`,
which skips `quiet_backtest()` -- so both also measured the PANDAS
indicator kernel while production runs numpy, and both paid to build
every diagnostic string before discarding it. 2026-10-03: both wrapped
in `quiet_backtest()`. Redirecting stdout to a StringIO is NOT the
same thing and was the earlier, wrong attempt here.

WHY A CURVE AND NOT ONE NUMBER
------------------------------
Per-candle cost is not constant. Every candle grows the analysis
window by one bar and recomputes indicators over the whole window, so
cost rises with position in the archive. A single measurement at 3000
candles extrapolated to 136k understates the total by roughly the
growth factor -- which is exactly how "150k: 5 min" turned out to be
optimistic.

So: run the same symbol at increasing depths, fit the marginal cost
per candle in the TAIL (not the mean, which is dragged down by the
cheap warm-up), and project from the tail slope. The tail slope is
what a real full-archive leg actually experiences.

CPU TIME, NOT WALL TIME
-----------------------
Wall time on this box is contaminated: two other sessions have been
running CPU burners throughout. `time.process_time()` counts only
this process's CPU, so contention stretches wall time without
touching the number that reflects how much work the engine does.
Both are printed so the gap is visible rather than hidden.

Usage:
    python -X utf8 -m tools.leg_speed_curve
    python -X utf8 -m tools.leg_speed_curve --symbol ETHUSD --depths 2000,6000,12000
"""

import argparse
import time

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from core.quiet import quiet_backtest
from market_data.candle_service import CandleService


def run_depth(candles, symbol, mode, balance=10000.0):
    """One depth. Returns (wall, cpu, decisions, trades)."""
    wall0, cpu0 = time.perf_counter(), time.process_time()
    # quiet_backtest(), not a StringIO redirect. The redirect silences
    # the output but leaves the CALL SITES alive -- every
    # debug_gate.maybe_print(...) still builds its f-string and calls
    # emit() -- and, worse, leaves IndicatorEngine on pandas. Only the
    # wrapper does both: NullStream plus AEGIS_QUIET=1 so those call
    # sites are no-ops, and the swap onto the numpy kernel. This tool
    # exists to measure the engine, so measuring the slower engine is
    # not a rounding error. 2026-10-03.
    with quiet_backtest():
        result = BacktestRunner(AnalysisService()).engine.run(
            candles=candles, balance=balance, symbol=symbol,
            trade_mode=mode)
    wall = time.perf_counter() - wall0
    cpu = time.process_time() - cpu0
    return (wall, cpu,
            len(result.get("decisions") or []),
            len(result.get("completed_trades") or []))


def _export_path(symbol, mode, balance):
    """Where one leg's export lives. Shared by the writer and --resume
    so the two can never disagree about what 'already done' means."""
    from core.paths import DATA_DIR
    tag = ("%g" % float(balance)).replace(".", "p")
    return DATA_DIR / "backtests" / f"{symbol}_{mode}_w{tag}_latest.json"


def _leg_is_done(symbol, mode, balance):
    """True when this leg already produced a usable export.

    A file only counts as done if it parses AND carries a real
    starting_balance. The hollow-export bug wrote a well-formed JSON
    file whose every summary field was None, so existence alone is not
    evidence of anything -- exactly the check that would have let a
    --resume silently skip a leg that never really ran.
    """
    path = _export_path(symbol, mode, balance)
    if not path.exists():
        return False
    try:
        import json
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return False
    summary = data.get("summary") or {}
    return summary.get("starting_balance") is not None


def _save_export(result, candles, symbol, mode, balance):
    """Write this leg's JSON export, exactly as previous rounds did.

    WHY NOT THE DEFAULT PATH (2026-10-04)
    -------------------------------------
    ``save_run_export`` with no destination writes
    ``data/backtests/<SYM>_<MODE>_latest.json``. This round runs the
    SAME eight legs twice -- once per wallet -- so the second pass
    would silently overwrite the first pass's "latest" pointer, and
    the corpus I analysed on 2026-10-03 would be gone with it.

    So the destination is explicit and carries the wallet in the
    name. ``archive_export`` inside ``save_run_export`` still files a
    copy under the active round folder, which is what gives the round
    its ``output/<folder>/`` archive.
    """
    from backtesting.backtest_report import BacktestReport
    from backtesting.run_export import save_run_export
    from backtesting.strategy_performance import StrategyPerformance

    # build_export reads result["result"] / ["report"] /
    # ["strategy_performance"] -- the shape BacktestRunner.run()
    # returns. This tool calls engine.run() directly so it can own the
    # ProgressTracker (the runner builds its own, without a total, and
    # loses the ETA backtest_status.bat shows). So the report layer is
    # rebuilt here around our engine result.
    #
    # Passing the raw engine dict instead produces a SILENTLY HOLLOW
    # export: every summary field None, zero strategy_stats, no CI,
    # exit code 0. That is exactly what the first smoke test wrote.
    payload = {
        "result": result,
        "report": BacktestReport().generate(result),
        "strategy_performance": StrategyPerformance().analyze(result),
    }

    # `tag` is this file's label for a wallet in every other print, and
    # it was never defined in this function: the two messages below raised
    # NameError, which the `except Exception` above swallowed into an
    # "EXPORT FAILED" line that named no cause.
    tag = "%g" % float(balance)
    destination = _export_path(symbol, mode, balance)
    try:
        written = save_run_export(
            payload,
            destination=destination,
            candles=candles,
            resolution="1m",
            parameters={"mode": mode, "symbol": symbol, "wallet": balance},
        )
    except Exception as error:  # noqa: BLE001 - an export must not lose a leg
        print(f"[{symbol} {mode} w{tag}] EXPORT FAILED: {error}", flush=True)
        return None
    print(f"[{symbol} {mode} w{tag}] wrote {written.name}", flush=True)
    return str(written)


def full_leg(symbol, mode, balance=10000.0, export=True):
    """A whole archive, timed, with a starvation verdict.

    This is the shape a production leg actually has, so it is where
    the detector earns its keep: a per-candle number taken while the
    machine is contended describes the machine, not the engine.

    Also writes a progress heartbeat, because a run nobody can watch
    is a run nobody can tell is alive. tools.backtest_status and the
    GUI both read these; without them an eight-leg round was
    invisible except by tailing a log file.
    """
    from tools.starvation import StarvationWatch

    archive = CandleService().load(symbol=symbol, resolution="1m")
    if not archive:
        return None
    watch = StarvationWatch(f"{symbol} {mode}")
    row = _run_with_progress(archive, symbol, mode, balance=balance,
                             export=export)
    report = watch.report()
    return {
        "symbol": symbol, "mode": mode,
        "candles": len(archive), "wall_s": row["wall_s"], "cpu_s": row["cpu"],
        "ms_per_candle": row["cpu"] / len(archive) * 1000.0,
        "decisions": row["decisions"], "trades": row["trades"],
        # P&L. Added 2026-10-03 because a round reported trade counts
        # and speed but NO profit, which made the result impossible to
        # judge -- "765 trades" says nothing about whether any of them
        # were worth taking. The engine already returns these at the top
        # level of its result dict.
        "net_pnl": row["net_pnl"],
        "wallet": balance,
        "export_path": row.get("export_path"),
        "start_balance": row["start_balance"],
        "end_balance": row["end_balance"],
        "return_pct": row["return_pct"],
        "cpu_share": report["cpu_share"], "verdict": report["verdict"],
        "starved": report["starved"],
    }


def _run_with_progress(archive, symbol, mode, balance=10000.0,
                        export=True):
    """run_depth plus a ProgressTracker heartbeat every candle.

    The tracker throttles its own disk writes, so this does not cost
    the run anything measurable -- which is why it belongs here rather
    than in a wrapper the caller has to remember to use.
    """
    from backtesting.progress import ProgressTracker

    total = len(archive)
    tracker = ProgressTracker(symbol=symbol, mode=mode, total=total)
    wall0, cpu0 = time.perf_counter(), time.process_time()
    analyzed = 0
    decisions = 0
    trades = 0

    with quiet_backtest():
        engine = BacktestRunner(AnalysisService()).engine
        # `progress` is a run() PARAMETER (backtest_engine.py:885),
        # not an attribute. Assigning engine.progress_tracker silently
        # did nothing -- the engine kept calling its own None and the
        # heartbeat stayed at analyzed=0.
        result = engine.run(candles=archive, balance=balance,
                            symbol=symbol, trade_mode=mode,
                            progress=tracker)
    tracker.finish()
    wall = time.perf_counter() - wall0
    cpu = time.process_time() - cpu0
    decisions = len(result.get("decisions") or [])
    trades = len(result.get("completed_trades") or [])
    start = float(result.get("starting_balance") or 0.0)
    end = float(result.get("ending_balance") or 0.0)
    net = float(result.get("net_pnl") or 0.0)
    export_path = None
    if export:
        export_path = _save_export(result, archive, symbol, mode, balance)
    return {"wall_s": wall, "cpu": cpu,
            "decisions": decisions, "trades": trades,
            "net_pnl": net, "start_balance": start, "end_balance": end,
            "return_pct": ((end - start) / start * 100.0) if start else 0.0,
            "export_path": export_path}


def _one_full_leg(symbol, mode):
    row = full_leg(symbol, mode)
    if row is None:
        print(f"no archive for {symbol}")
        return 1
    print("=" * 74)
    print(f"FULL LEG  {row['symbol']} {row['mode']}  "
          f"({row['candles']:,} candles)")
    print("=" * 74)
    print(f"  wall          {row['wall_s']:>10.1f} s  ({row['wall_s'] / 60:.1f} min)")
    print(f"  cpu           {row['cpu_s']:>10.1f} s  ({row['cpu_s'] / 60:.1f} min)")
    print(f"  ms/candle     {row['ms_per_candle']:>10.3f}   (CPU basis)")
    print(f"  decisions     {row['decisions']:>10}")
    print(f"  trades        {row['trades']:>10}")
    print(f"  net pnl       {row['net_pnl']:>10.2f}")
    print(f"  balance       {row['start_balance']:>10.2f} -> "
          f"{row['end_balance']:.2f}   ({row['return_pct']:+.2f}%)")
    print("-" * 74)
    print(f"  {row['verdict']}")
    return 0


LEGS = [("BTCUSD", "SWING"), ("ETHUSD", "SWING"),
        ("SOLUSD", "SWING"), ("DOGEUSD", "SWING"),
        ("BTCUSD", "SCALP"), ("ETHUSD", "SCALP"),
        ("SOLUSD", "SCALP"), ("DOGEUSD", "SCALP")]


def _all_legs(wallets=(10000.0,), resume=False):
    """The eight production legs, back to back, once per wallet.

    Takes the engine lock so this cannot run beside another engine --
    which is the whole point of the lock, and the reason the verdict
    should read UNCONTENDED.

    WALLET SIZE IS A REAL EXPERIMENT AXIS (2026-10-04)
    -----------------------------------------------
    The operator asked for the same legs at a small wallet. It is
    worth being explicit about what it does and does not change:
    the engine floors every trade to 1 lot (backtest_engine.py:866,
    ``max(1, int(qty / lot_size))``) and applies NO leverage cap, so
    a $10 wallet still trades 1 lot -- 1.5x to 12x the wallet
    depending on symbol. Per-trade P&L is therefore unchanged by
    the wallet; what changes is how violently the equity curve
    moves, and how many consecutive losses a small wallet absorbs.

    """
    from core.engine_lock import engine_lock

    from backtesting.dated_export import begin_round, end_round

    # Own the round end to end (2026-10-04).
    #
    # begin_round() is RE-ENTRANT: with a round already active it
    # returns it untouched, so joining an operator-started round
    # still works. What it guarantees is that a round driven from
    # here is never left in the 'active' slot forever -- which is
    # how round 9 ended up named '9 03-10-26 2151 to 2151' and dated
    # to the wrong day, and how a later round's Case-B reclaim had
    # to sweep it into _abandoned/.
    begin_round()

    with engine_lock(wait=True) as acquired:
        if not acquired:
            print("ENGINE BUSY -- another backtest engine is running.")
            print("Refusing to start a second one.")
            return 75
        rows = []
        skipped = []
        for wallet in wallets:
            for symbol, mode in LEGS:
                tag = ("%g" % float(wallet))
                # RESUME (2026-10-04)
                # --------------
                # The operator's standing instruction is NOT to stop or
                # restart a round: every additional leg surfaces more
                # defects, and the defects get fixed as they appear.
                # But re-running the round from the top would throw away
                # hours of compute on legs already finished, which is
                # its own kind of waste. So a leg whose export already
                # exists and carries a real starting_balance is SKIPPED
                # and counted as skipped -- it is neither re-run nor
                # silently reported as a result of this pass.
                if resume and _leg_is_done(symbol, mode, wallet):
                    print(f"[{symbol} {mode} w{tag}] SKIP -- already exported",
                          flush=True)
                    skipped.append(f"{symbol} {mode} w{tag}")
                    continue
                print(f"[{symbol} {mode} w{tag}] running full archive ...",
                      flush=True)
                row = full_leg(symbol, mode, balance=wallet)
                if row is None:
                    print(f"[{symbol} {mode} w{tag}] NO ARCHIVE", flush=True)
                    continue
                rows.append(row)
                print(f"   {row['cpu_s'] / 60:6.1f} min cpu | "
                      f"{row['ms_per_candle']:.3f} ms/candle | "
                      f"{row['trades']:>4} trades | "
                      f"pnl {row['net_pnl']:+9.2f} "
                      f"({row['return_pct']:+.2f}%) | "
                      f"{'STARVED' if row['starved'] else 'ok'}", flush=True)

    print()
    print("=" * 92)
    print("EIGHT-LEG ROUND (per wallet)")
    print("=" * 92)
    print(f"{'leg':<22} {'wallet':>8} {'min cpu':>9} {'ms/candle':>11} "
          f"{'trades':>8} {'net pnl':>11} {'return%':>10}  verdict")
    print("-" * 92)
    for row in rows:
        flag = "STARVED" if row["starved"] else "ok"
        label = row["symbol"] + " " + row["mode"]
        print(f"{label:<22} {float(row['wallet']):>8.2f} "
              f"{row['cpu_s'] / 60:>9.1f} {row['ms_per_candle']:>11.3f} "
              f"{row['trades']:>8} {row['net_pnl']:>+11.2f} "
              f"{row['return_pct']:>+9.2f}%  {flag}")
    if rows:
        # Per-wallet subtotals. Two wallets on the same eight legs
        # is two experiments, and summing them into one number would
        # answer a question nobody asked.
        by_wallet = {}
        for row in rows:
            slot = by_wallet.setdefault(float(row["wallet"]),
                                        {"cpu": 0.0, "pnl": 0.0, "n": 0})
            slot["cpu"] += row["cpu_s"]
            slot["pnl"] += row["net_pnl"]
            slot["n"] += 1
        total = sum(r["cpu_s"] for r in rows)
        print("-" * 92)
        for wallet in sorted(by_wallet):
            slot = by_wallet[wallet]
            print(f"WALLET ${wallet:<7.2f}  {slot['cpu'] / 60:>7.1f} min cpu  "
                  f"net {slot['pnl']:>+9.2f}  "
                  f"({slot['pnl'] / wallet * 100:+.1f}% on wallet)  "
                  f"over {slot['n']} legs")
        print("-" * 92)
        print(f"{'TOTAL':<22} {'all':>8} {total / 60:>9.1f} min cpu "
              f"({total / 3600:.2f} h)")
        starved = [r for r in rows if r["starved"]]
        if starved:
            print(f"\n{len(starved)} leg(s) ran STARVED. Those timings describe")
            print("the machine, not the engine -- do not optimise against them.")
        else:
            print("\nNo leg was starved; every timing above is the engine's.")

    # Stamp the round closed: renames the folder with its real end
    # time and writes _complete.json, which is what marks it immune
    # to a future round's Case-B reclaim. Left open, the folder keeps
    # a provisional 'HHMM to HHMM' name and gets swept into
    # _abandoned/ -- and its start stamp keeps describing whichever
    # day the round was opened, not the day the work ran.
    if skipped:
        print(f"\n{len(skipped)} leg(s) SKIPPED as already exported: "
              + ", ".join(skipped))
        print("These are PREVIOUS results, not this pass. Their rows are")
        print("absent from the table above on purpose.")
    closed = end_round()
    if closed:
        print()
        print(f"ROUND CLOSED -> {closed.name}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--depths", default="2000,6000,12000,24000")
    parser.add_argument("--full-leg", action="store_true",
                        help="one full archive, with a starvation verdict")
    parser.add_argument("--all-legs", action="store_true",
                        help="all eight production legs, once per wallet")
    parser.add_argument("--resume", action="store_true",
                        help="skip legs whose export already exists")
    parser.add_argument("--balance", default="10,50",
                        help="comma-separated starting wallets per leg "
                             "(default 10,50)")
    args = parser.parse_args(argv)

    if args.all_legs:
        wallets = []
        for chunk in str(args.balance).split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            value = float(chunk)
            if value <= 0:
                print(f"wallet must be > 0, got {value}")
                return 1
            wallets.append(value)
        if not wallets:
            print("no usable --balance value")
            return 1
        return _all_legs(wallets, resume=args.resume)
    if args.full_leg:
        return _one_full_leg(args.symbol, args.mode)

    archive = CandleService().load(symbol=args.symbol, resolution="1m")
    if not archive:
        print(f"no archive for {args.symbol}")
        return 1

    depths = [int(d) for d in args.depths.split(",") if d.strip()]
    depths = [d for d in depths if d < len(archive)]
    if not depths:
        print("no usable depths")
        return 1

    print("=" * 74)
    print(f"ENGINE THROUGHPUT CURVE  {args.symbol} {args.mode}  "
          f"(archive {len(archive):,} candles)")
    print("=" * 74)
    print(f"{'candles':>9} {'wall_s':>8} {'cpu_s':>8} {'ms/candle':>11} "
          f"{'decisions':>10} {'trades':>7}")
    print("-" * 74)

    rows = []
    for depth in depths:
        window = archive[-depth:] if depth < len(archive) else archive
        wall, cpu, decisions, trades = run_depth(window, args.symbol, args.mode)
        ms = cpu / depth * 1000.0
        rows.append((depth, cpu, ms))
        print(f"{depth:>9,} {wall:>8.1f} {cpu:>8.1f} {ms:>11.3f} "
              f"{decisions:>10} {trades:>7}")

    # Marginal cost between the last two depths. This is the slope a
    # long leg actually rides, and it is higher than the mean because
    # the early candles are cheap (short windows).
    if len(rows) >= 2:
        (d0, c0, _), (d1, c1, _) = rows[-2], rows[-1]
        marginal = (c1 - c0) / (d1 - d0) * 1000.0
        print("-" * 74)
        print(f"marginal cost over the last {d1 - d0:,} candles: "
              f"{marginal:.3f} ms/candle (CPU)")
        print("\nprojections at the TAIL slope (pessimistic, assumes the "
              "marginal\ncost holds for every remaining candle):")
        for target in (86_000, 136_000, 150_000):
            if target > len(archive):
                continue
            seconds = marginal * target / 1000.0
            print(f"  {target:>7,} candles : {seconds / 60:>6.1f} min "
                  f"({seconds / 3600:>4.2f} h)")
        print("\nprojections at the MEAN slope (optimistic, what a single "
              "short run\nreports -- this is the number that has been "
              "quoted all along):")
        mean_ms = rows[-1][2]
        for target in (86_000, 136_000, 150_000):
            if target > len(archive):
                continue
            seconds = mean_ms * target / 1000.0
            print(f"  {target:>7,} candles : {seconds / 60:>6.1f} min "
                  f"({seconds / 3600:>4.2f} h)")

    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
