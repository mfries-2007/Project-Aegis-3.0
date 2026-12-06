"""Benchmark ONE always-on scanner tick, with the I/O stubbed out.

    python -X utf8 -m tools.scanner_tick_bench --ticks 100

WHAT IS MEASURED
----------------
`app.services.always_on_scanner.scan_once()` -- the tick the GUI worker
(`ScannerWorker`) and `tools/scanner_loop.py` drive. The rotation, the
window resolution, the REAL `AnalysisService`/decision/strategy engines,
the automation payload and the ledger row all run. The number printed is
the CPU cost of one tick, which is the part a code change can move.

WHAT IS EXCLUDED (stated, not hidden)
------------------------------------
  * NETWORK. The terminal state service is a stub built in this file:
    candles, ticker, portfolio and positions come from a deterministic
    in-memory series, so there is no exchange call, no DNS, no candle
    cache fetch. `_feed_collector.refresh()` is stubbed out for the same
    reason -- it is demand-driven disk/network collection, not analysis.
  * PAPER-STORE I/O. `paper_trading_service.automation_tick()` and
    `update_price()` are no-ops here: in production they touch the paper
    ledger (data/paper_trading/*.jsonl). That cost is disk, and it grows
    with the archive, not with the decision path.
  * The watchdog heartbeat write is stubbed too (one small file per
    tick, not decision work).

What is NOT stubbed: the rotation ledger still gets written for real, but
to a TEMPORARY file that is deleted at the end, so a benchmark run can
never append to the production rotation log.

The synthetic series is generated once from a fixed seed per
(symbol, timeframe) and the window is rotated one bar per tick, so
successive ticks see different price action -- and therefore a realistic
mix of accepted and rejected candidates -- without any tape or network.

REAL-TERMINAL MODE
------------------
``--real-terminal`` drops the stub and drives a real
``TerminalStateService``: candle fetches, the ticker and the portfolio
become real exchange round-trips, and the paper engine's writes run for
real (trades/events/decision_context) so their cost counts.

Two things are still kept away from production state:
  * the paper store is redirected to a TEMPORARY directory (the paths are
    printed in the header), so the live paper ledger and admission trace
    are untouched;
  * the rotation ledger is the same temp file as in stubbed mode.
The watchdog heartbeat is stubbed in both modes: a benchmark that keeps
the production heartbeat fresh would hide a genuinely hung scanner from
`backtest_output/watchdog.ps1`.

``--interval`` spaces ticks by wall clock (the scanner's own interval is
30 s), so the run takes ``ticks x interval`` and each tick starts from a
clean timer phase instead of back-to-back.

Bar dedupe is cleared before each tick on purpose. In production a tick
whose newest bar has already been analysed returns
``{"skipped": "bar_seen"}`` in microseconds; measuring that would say
nothing about the analysis path. Every tick here does the full work.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import tempfile
import zlib
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BAR_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400}

# A plausible anchor price per symbol keeps the strategies' percentage
# geometry (ATR, fee wall, tick sizes) in the range they were tuned for.
ANCHOR_PRICE = {
    "BTCUSD": 65000.0,
    "ETHUSD": 3200.0,
    "XRPUSD": 0.62,
    "DOGEUSD": 0.062,
    "SOLUSD": 150.0,
    "PAXGUSD": 2400.0,
}


class _Series:
    """A deterministic pseudo-random walk for one (symbol, timeframe)."""

    def __init__(self, symbol, timeframe, bars=4096):
        self.bar_seconds = BAR_SECONDS[timeframe]
        # zlib.crc32, not hash(): Python salts str hashes per process, so
        # hash() would give a DIFFERENT series every run and the same
        # --ticks would print a different distribution each time.
        seed = zlib.crc32(
            ("%s|%s" % (symbol.upper(), timeframe)).encode("utf-8"))
        rng = random.Random(seed)
        price = ANCHOR_PRICE.get(symbol.upper(), 100.0)
        # Volatility per bar, scaled so a 1m series is calm and a 4h one
        # moves, the way the real archives do.
        vol = 0.0015 * math.sqrt(self.bar_seconds / 60.0)
        rows = []
        stamp = 1_700_000_000
        for _ in range(bars):
            drift = rng.gauss(0.0, vol)
            open_price = price
            close_price = max(open_price * (1.0 + drift), 1e-9)
            wick = abs(rng.gauss(0.0, vol)) * open_price
            high = max(open_price, close_price) + wick
            low = max(min(open_price, close_price) - wick, 1e-9)
            rows.append({
                "time": stamp,
                "open": round(open_price, 8),
                "high": round(high, 8),
                "low": round(low, 8),
                "close": round(close_price, 8),
                "volume": round(abs(rng.gauss(100.0, 40.0)) + 1.0, 4),
            })
            price = close_price
            stamp += self.bar_seconds
        self.rows = rows

    def window(self, count, last_time, rotate):
        """`count` bars ending exactly at `last_time`, rotated by `rotate`."""
        count = max(2, min(int(count), len(self.rows)))
        end = len(self.rows) - 1 - (rotate % max(1, len(self.rows) - count))
        start = end - count + 1
        slice_ = self.rows[start:end + 1]
        first_time = last_time - (count - 1) * self.bar_seconds
        return [
            {
                "time": first_time + index * self.bar_seconds,
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "close": row["close"],
                "volume": row["volume"],
            }
            for index, row in enumerate(slice_)
        ]


class _Candles:
    def __init__(self, series, clock):
        self._series = series
        self._clock = clock

    def history(self, symbol, timeframe, start, end):
        timeframe = str(timeframe)
        series = self._series.setdefault(
            (symbol.upper(), timeframe),
            _Series(symbol, timeframe),
        )
        bar_seconds = BAR_SECONDS.get(timeframe, 60)
        # The newest COMPLETE bar, exactly like the real candle cache.
        last_time = int(end) - (int(end) % bar_seconds) - bar_seconds
        count = max(60, int((int(end) - int(start)) / bar_seconds) + 2)
        return series.window(count, last_time, self._clock["tick"])


class _Market:
    def __init__(self, candles):
        self.candles = candles


class _Ticker:
    def __init__(self, candles):
        self._candles = candles
        self._clock = candles._clock

    def price(self, symbol):
        now = int(time.time())
        rows = self._candles.history(symbol, "1m", now - 300, now)
        return float(rows[-1]["close"]) if rows else 100.0


class _Portfolio:
    def __init__(self, balance=10000.0):
        self._balance = balance

    def build(self):
        return {"balance": self._balance, "equity": self._balance,
                "positions": []}


class _Positions:
    def build(self):
        return []

    def for_symbol(self, positions, symbol):
        return None


class _Terminal:
    """The stubbed terminal state service `scan_once(services=...)` wants."""

    def __init__(self, candles):
        self.market = _Market(candles)
        self.ticker = _Ticker(candles)
        self.portfolio = _Portfolio()
        self.positions = _Positions()


def _redirect_paper_store(temp_dir):
    """Point the paper engine's writes at a throwaway directory.

    The engine keeps its paths on the storage object (path, events_path,
    context_path) and the admission trace keeps a module attribute, so
    both are reassigned before the first tick. The writes still HAPPEN --
    that is the I/O the real-terminal mode exists to measure -- they just
    never land in data/paper_trading/.
    """
    import app.services.paper_trading_service as paper_module
    from app.services import admission_trace

    storage = paper_module.paper_trading_service.engine.storage
    storage.path = temp_dir / "trades.jsonl"
    storage.events_path = temp_dir / "events.jsonl"
    storage.context_path = temp_dir / "decision_context.jsonl"
    admission_trace.TRACE_PATH = temp_dir / "admission_trace.jsonl"
    return {
        "trades": storage.path,
        "events": storage.events_path,
        "context": storage.context_path,
        "admission_trace": admission_trace.TRACE_PATH,
    }


def _install_stubs(scanner, ledger_path, real=False, redirect_paper=False,
                   temp_dir=None):
    """Replace every I/O the tick would do outside the measured path.

    Stubbed mode replaces the network and the paper store; real-terminal
    mode leaves both alone (only the paper store is redirected when
    `redirect_paper` is on). The watchdog heartbeat is stubbed in BOTH
    modes: a benchmark that keeps the production heartbeat fresh would
    make a genuinely hung scanner look alive to the watchdog.
    """
    import app.services.paper_trading_service as paper_module
    import core.watchdog as watchdog

    watchdog.write_heartbeat = lambda **kwargs: None

    # The rotation ledger is real, but it lands in a throwaway directory.
    scanner.LEDGER_PATH = ledger_path

    paper = paper_module.paper_trading_service
    # Both modes: a tick that skips on "automation_disabled" measures
    # nothing, and the operator's live GUI process owns that switch.
    paper.automation_enabled = lambda: True

    if real:
        paper_paths = {}
        if redirect_paper and temp_dir is not None:
            paper_paths = _redirect_paper_store(temp_dir)
        return paper_paths

    paper.automation_tick = lambda payload: None
    paper.update_price = lambda symbol, price: None

    from app.services import execution_safety_service as safety_module

    safety_module.execution_safety_service.is_engaged = lambda: False

    # Demand-driven feed collection: network + candle archive writes.
    scanner._feed_collector.refresh = lambda *args, **kwargs: None
    return {}


def _percentile(sorted_values, fraction):
    """Nearest-rank percentile: no interpolation, no numpy dependency."""
    if not sorted_values:
        return float("nan")
    index = min(len(sorted_values) - 1,
                max(0, int(math.ceil(fraction * len(sorted_values))) - 1))
    return sorted_values[index]


def _histogram(values, bins=10):
    if not values:
        return []
    low, high = min(values), max(values)
    if high <= low:
        return [(low, high, len(values))]
    width = (high - low) / bins
    counts = [0] * bins
    for value in values:
        slot = min(bins - 1, int((value - low) / width))
        counts[slot] += 1
    return [
        (low + index * width, low + (index + 1) * width, count)
        for index, count in enumerate(counts)
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Benchmark one always-on scanner tick (I/O stubbed).")
    parser.add_argument("--ticks", type=int, default=100,
                        help="measured ticks (default: 100)")
    parser.add_argument("--warmup", type=int, default=5,
                        help="unmeasured ticks first (default: 5)")
    parser.add_argument("--symbols", default=None,
                        help="comma-separated subset of the rotation (default: focused only; use with --all-symbols to override the focus gate)")
    parser.add_argument(
        "--all-symbols", action="store_true",
        help="ignore the operator focus gate, so the rotation covers every "
             "available symbol instead of only the focused one")
    parser.add_argument(
        "--real-terminal", action="store_true",
        help="drive a real TerminalStateService (network) instead of the "
             "in-memory stub")
    parser.add_argument(
        "--interval", type=float, default=0.0,
        help="seconds between tick starts (production scanner interval is "
             "30); 0 = back-to-back")
    parser.add_argument(
        "--redirect-paper", dest="redirect_paper", action="store_true",
        default=None,
        help="point the paper store at a temp dir (default: on with "
             "--real-terminal, off otherwise)")
    parser.add_argument(
        "--no-redirect-paper", dest="redirect_paper", action="store_false",
        help="let the paper engine write to the production paper ledger")
    args = parser.parse_args(argv)

    from app.services import always_on_scanner as scanner

    temp_dir = Path(tempfile.mkdtemp(prefix="aegis_tick_bench_"))
    ledger_path = temp_dir / "rotation_log.jsonl"
    redirect_paper = (bool(args.real_terminal) if args.redirect_paper is None
                      else bool(args.redirect_paper))
    paper_paths = _install_stubs(
        scanner, ledger_path,
        real=bool(args.real_terminal),
        redirect_paper=redirect_paper,
        temp_dir=temp_dir,
    )

    clock = {"tick": 0}
    symbols_val = args.symbols
    wanted = {name.strip().upper() for name in (symbols_val or "").split(",")
              if name.strip()}

    if args.real_terminal:
        from app.services.terminal_state_service import TerminalStateService

        terminal = TerminalStateService()
    else:
        candles = _Candles({}, clock)
        terminal = _Terminal(candles)

    scanner.reset_for_tests()
    # If --symbols was given (non-empty), open the focus gate for those
    # symbols. This lets the benchmark measure a custom subset while still
    # exercising the focus-gate machinery (paper allocation, etc.).
    if symbols_val:
        # Ensure the wanted symbols are in the available roster; if not,
        # they're still added to the focus so the rotation includes them.
        from app.services.symbol_service import symbol_service as _ss
        available = tuple(s for s in _ss.available())
        focused = tuple(s for s in wanted if s.upper() in available)
        if focused:
            scanner.FOCUS_SYMBOLS = frozenset(focused)
        else:
            # None of the wanted symbols are available; fall back to
            # the global roster by disabling the focus gate.
            scanner.FOCUS_SYMBOLS = frozenset()
    if args.all_symbols:
        # Off by default: the operator focus gate is real behaviour and a
        # benchmark that silently ignored it would report a tick the live
        # app never runs. With it, the rotation covers the whole roster so
        # the distribution spans symbols and both modes.
        scanner.FOCUS_SYMBOLS = frozenset()
    # Resolve the rotation ONCE, outside the measurement: `_pairs()` reads
    # the symbol service and the dormancy/focus config, which is roster
    # work rather than per-tick work.
    pairs = [
        (symbol, mode) for symbol, mode in scanner._pairs()
        if not wanted or symbol.upper() in wanted
    ]
    if not pairs:
        print("no rotation pairs matched --symbols %r" % args.symbols,
              file=sys.stderr)
        return 2
    samples = []
    outcomes = {}
    errors = []

    total = max(0, args.warmup) + max(0, args.ticks)
    for tick in range(total):
        clock["tick"] = tick
        # Bar dedupe would turn ticks 2..N into a microsecond no-op, and an
        # outage backoff would do the same after one failed tick. Both are
        # policy, not tick cost: clear them so every tick is independent
        # and the distribution measures the analysis path alone.
        scanner._last_bar_analyzed.clear()
        scanner._consecutive_failures = 0
        scanner._outage_started_at = None
        scanner._outage_failures = 0
        scanner._last_failure_at = 0.0
        started = time.perf_counter()
        try:
            result = scanner.scan_once(services=terminal)
            failure = None
        except BaseException as error:  # noqa: BLE001 - one bad tick is data
            result = None
            failure = repr(error)
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        if args.interval > 0:
            time.sleep(max(0.0, args.interval - (time.perf_counter() - started)))

        if tick < args.warmup:
            continue
        samples.append(elapsed_ms)
        if failure is not None:
            errors.append(failure)
            outcomes["error"] = outcomes.get("error", 0) + 1
            continue
        label = result.get("skipped") or (
            "ready" if result.get("ready") else "no_candidate")
        outcomes[label] = outcomes.get(label, 0) + 1

    ledger_rows = 0
    try:
        if ledger_path.exists():
            ledger_rows = len([
            line for line in
                ledger_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ])
    finally:
        # Leave no trace: the temp ledger is never the production one.
        for path in sorted(temp_dir.glob("*"), reverse=True):
            try:
                path.unlink()
            except OSError:
                pass
        try:
            temp_dir.rmdir()
        except OSError:
            pass

    if not samples:
        print("no ticks measured", file=sys.stderr)
        return 2

    ordered = sorted(samples)
    print(
        "scanner tick benchmark: %d ticks x %d pairs (%s)"
        % (len(samples), len(pairs),
           ", ".join(sorted({s for s, _ in pairs})))
    )
    print(
        "  terminal: %s   interval: %s   paper store: %s"
        % (
            "REAL (network)" if args.real_terminal else "in-memory stub",
            ("%.1fs" % args.interval) if args.interval else "back-to-back",
            (", ".join(str(path) for path in paper_paths.values())
            if paper_paths else
            ("production paths (redirect disabled)" if args.real_terminal else "stubbed (no writes)")),
    )
    print(
        "  mean %7.2f ms   p50 %7.2f ms   p90 %7.2f ms   "
        "p99 %7.2f ms   max %7.2f ms"
        % (
            statistics.fmean(ordered),
            _percentile(ordered, 0.50),
            _percentile(ordered, 0.90),
            _percentile(ordered, 0.99),
            ordered[-1],
        )
    )
    print(
        "  min %7.2f ms   spread %7.2f ms   ledger rows %d"
        % (ordered[0], ordered[-1] - ordered[0], ledger_rows)
    )
    print("  outcomes: " + ", ".join(
        "%s=%d" % item for item in sorted(outcomes.items())))
    print("  distribution (ms):")
    for low, high, count in _histogram(samples):
        bar = "#" * int(round(40.0 * count / max(1, max(
            1, len(samples)))))
        print("    %7.2f - %7.2f  %4d  %s" % (low, high, count, bar))

    if errors:
        print("\n  tick errors (%d):" % len(errors), file=sys.stderr)
        for message in errors[:5]:
            print("    " + message, file=sys.stderr)
    nl = chr(10)
    if args.real_terminal:
        note = (
            nl + "  NOTE: exchange round-trips (candles, ticker, "
            "portfolio, positions, feed collection)"
            + nl + "  and paper-store writes ARE included. The paper store "
            "and the rotation ledger"
            + nl + "  are temporary files (deleted after the run); the "
            "watchdog heartbeat is stubbed."
            + nl + "  Machine-readable: "
        )
    else:
        note = (
            nl + "  NOTE: network (terminal + feed collection) and "
            "paper-store I/O are stubbed out;"
            + nl + "  this distribution is the CPU cost of the tick, not a "
            "wall-clock exchange latency."
            + nl + "  Machine-readable: "
    )
    print(
        note
        + json.dumps({
            "ticks": len(samples),
            "pairs": len(pairs),
            "mean_ms": round(statistics.fmean(ordered), 3),
            "p50_ms": round(_percentile(ordered, 0.50), 3),
            "p90_ms": round(_percentile(ordered, 0.90), 3),
            "p99_ms": round(_percentile(ordered, 0.99), 3),
            "max_ms": round(ordered[-1], 3),
            "min_ms": round(ordered[0], 3),
            "outcomes": outcomes,
            "errors": len(errors),
        })
    )
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())


