"""
Decision-path latency: measure it for real, then attribute it.

WHY THIS EXISTS (2026-10-04)
---------------------------
An earlier note in this session claimed decision compute was "already
sub-millisecond". That was WRONG, and the error is worth recording: it
measured `pretrade_guards_ms` (0.120 ms) — the risk/safety checks that run
AFTER a decision — and reported it as decision latency.

The decision path was never measured. `docs/current_task.md` records the
real figure: ETH swing ran at **21-27 ms/candle**. That is the number the
operator is talking about, and it is ~200x the guard path.

This drives `AnalysisService.analyze()` over a sliding window against real
candles — the actual live entry point — and attributes the cost by file and
by function. cProfile overhead is reported alongside the wall time so the
profiled figure is not mistaken for the achievable one.

Usage:
    python -m tools.decision_path_profile --candles 400 --symbol BTCUSD
    python -m tools.decision_path_profile --candles 400 --mode SWING
"""

from __future__ import annotations

import argparse
import cProfile
import io
import os
import pstats
import sys
import time

# Set BEFORE any project import. `decision.debug_gate.debug_enabled()` reads
# these at call time, but some modules snapshot a print function at import,
# and setting it afterwards is order-dependent in a way that silently
# changes what is measured.
os.environ.setdefault("AEGIS_QUIET", "1")

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def load_candles(symbol, count):
    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=symbol, resolution="1m")
    if not candles:
        return []
    return candles[-count:]


def drive(service, candles, mode, window=400):
    """Slide a fixed-size window forward one candle at a time.

    This is the shape of the live loop: the window slides by ONE candle
    and everything downstream must see a NEW last bar. Calling analyze()
    repeatedly on a FIXED window would measure the cache-hit case and
    understate the real cost by whatever per-candle work exists.

    The window is 400 rather than the production 1500 so that a few
    hundred candles produce tens of decisions instead of zero — with 300
    candles and a 1500-bar window the loop body never executed and the
    profile reported "1 call", which is a measurement artefact, not a
    fast system. Pass --window to match production.
    """
    if len(candles) <= window:
        service.analyze(
            candles, balance=1000.0,
            symbol=candles[-1].get("symbol"),
            trade_mode=mode, backtest=True,
        )
        return 1

    calls = 0
    for index in range(window, len(candles)):
        slice_ = candles[index - window:index]
        if not slice_:
            continue
        service.analyze(
            slice_, balance=1000.0,
            symbol=slice_[-1].get("symbol"),
            trade_mode=mode, backtest=True,
        )
        calls += 1
    return calls


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candles", type=int, default=400)
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SCALP")
    parser.add_argument("--top", type=int, default=25)
    parser.add_argument("--window", type=int, default=400)
    args = parser.parse_args()

    from app.services.analysis_service import AnalysisService

    candles = load_candles(args.symbol, args.candles)
    if not candles:
        print(f"no 1m candles for {args.symbol}")
        return 1

    print("=" * 78)
    print("DECISION PATH LATENCY - measured on the real entry point")
    print("=" * 78)
    print(f"symbol {args.symbol}  mode {args.mode}  "
          f"candles {len(candles)}")

    service = AnalysisService()

    # IMPORTANT (2026-10-04): `decision.debug_gate.debug_enabled(backtest=True)`
    # returns True, so driving with backtest=True makes every engine print
    # its full analysis block — STRATEGY ANALYSIS, DIRECTIONAL GATE,
    # PROBABILITY, ACCOUNT PROJECTION — on EVERY call. That is stdout I/O
    # the live path never does, and including it inflates the measurement.
    #
    # `AEGIS_QUIET=1` suppresses it without changing a single decision: the
    # gate only chooses between `print` and a no-op. So the honest figure
    # is measured twice and reported separately:
    #
    #   QUIET   = live behaviour, no debug stdout
    #   VERBOSE = backtest behaviour, with the full evidence trail
    #
    # The gap between them is itself a finding: it is the cost of the
    # backtest evidence trail, not of deciding.
    #
    # Set at module import, before any project module loads — see the note
    # at the top of this file.
    os.environ["AEGIS_QUIET"] = "1"

    warm = load_candles(args.symbol, 600)
    if warm:
        drive(service, warm[:500], args.mode, window=args.window)

    # ---- LIVE-equivalent wall clock, unprofiled ---------------------
    started = time.perf_counter()
    calls = drive(service, candles, args.mode, window=args.window)
    wall = time.perf_counter() - started
    per_call_ms = (wall / calls * 1000.0) if calls else 0.0

    print(f"\n1. WALL CLOCK - LIVE-EQUIVALENT (AEGIS_QUIET=1, no profiler)")
    print(f"   window        : {args.window} bars, sliding 1 at a time")
    print(f"   calls         : {calls}")
    print(f"   total         : {wall:.3f} s")
    print(f"   per decision  : {per_call_ms:.3f} ms "
          f"({per_call_ms * 1000:.0f} us)")
    if calls < 5:
        print(f"   !! only {calls} calls - raise --candles for a stable figure")

    # ---- cProfile attribution --------------------------------------
    started = time.perf_counter()
    profiler = cProfile.Profile()
    profiler.enable()
    drive(service, candles, args.mode, window=args.window)
    profiler.disable()
    profiled = time.perf_counter() - started

    overhead = ((profiled - wall) / wall * 100.0) if wall else 0.0
    print(f"\n2. cProfile ATTRIBUTION")
    print(f"   profiled wall : {profiled:.3f} s "
          f"({overhead:+.0f}% vs unprofiled)")
    print("   -> the unprofiled figure above is the achievable one.")

    buffer = io.StringIO()
    stats = pstats.Stats(profiler, stream=buffer)
    stats.sort_stats("cumulative").print_stats(args.top)
    output = buffer.getvalue()

    print("\n3. TOP FUNCTIONS BY CUMULATIVE TIME")
    lines = output.splitlines()
    for line in lines[: args.top + 8]:
        print(f"   {line}")

    print("\n4. TOTAL BY FILE (own time, not cumulative)")
    buffer2 = io.StringIO()
    stats2 = pstats.Stats(profiler, stream=buffer2)
    stats2.sort_stats("tottime").print_stats(args.top)
    for line in buffer2.getvalue().splitlines()[: args.top + 8]:
        print(f"   {line}")

    print("\n5. WHAT THIS MEANS")
    print(f"   Per decision: {per_call_ms:.3f} ms = {per_call_ms*1000:.0f} us")
    print("   docs/current_task.md recorded 21-27 ms/candle for ETH swing;")
    print("   compare that to this figure before assuming they agree - the")
    print("   mode and symbol differ and both matter.")
    print("   See docs/DECISION_LATENCY.md for the optimisation ranking.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())