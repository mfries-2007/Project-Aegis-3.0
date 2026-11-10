"""Why does entry supply starve? Per-strategy rejection decomposition + counterfactuals.

Gate 1.7 / P1.7. `tools/no_valid_candidate_diagnosis` proved that ~94% of
XRPUSD SWING ticks carry NO strategy direction and that the confidence
floor is irrelevant (floor 40 would still yield 0 execution_ready). This
tool answers the remaining question: WHICH strategy rejects each tick,
on WHICH reason, and would ANY single legitimate relaxation produce
setups on this tape?

Read-only, like every diagnosis tool: `backtest=True` so the order path
is unreachable; the shipped config is never modified (sweeps patch class
attributes in-process and restore them).

What it measures, per strategy of the REAL production roster
(`StrategyEngine(symbol)`, so per-symbol moulding applies):

  * valid signals on the window, with confidence distribution,
  * every invalid reason, with numbers stripped so counters collapse,
  * counterfactual sweeps: the same ticks re-scored with one threshold
    relaxed at a time, reporting how many ADDITIONAL valid signals per
    window that single change would produce.

And tape-level margins that decide whether a relaxation is honest:

  * ATR(14) distribution vs the two shipped MIN_ATR floors
    (Breakout 0.0008, Momentum 0.0015),
  * breakout-detector fire rate (the detector, not the filters, is
    Breakout's upstream),
  * fresh (unmitigated) order-block supply.

A valid strategy signal is NOT an edge and NOT an execution_ready tick:
anything this tool surfaces as a candidate change still owes the
four-step validation (regenerated export, walk-forward OOS, M1 bar
P(exp<=0) <= 0.20 at n >= 30, fee-share check) before any shipped
config moves. The standing rule holds: bars are never lowered.

Usage:
    python -X utf8 -m tools.entry_supply_probe \\
        --symbols XRPUSD --candles 10000 --stride 4
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import io
import json
import os
import re
import time
from pathlib import Path

os.environ["AEGIS_QUIET"] = "1"

from config.strategy_config import normalize_symbol  # noqa: E402
from tools import diagnosis_context  # noqa: E402

_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _collapse(reason):
    """Strip numbers so near-identical reasons share a counter bucket."""
    text = _NUMBER.sub("<n>", str(reason or "<no reason>"))
    return text[:90]


def _percentiles(values):
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)

    def at(fraction):
        return ordered[min(n - 1, int(round(fraction * (n - 1))))]

    return {"n": n, "min": ordered[0], "p10": at(0.10), "p50": at(0.50),
            "p90": at(0.90), "max": ordered[-1]}


def _share(part, whole):
    return f"{(100.0 * part / whole):5.1f}%" if whole else "   0.0%"


def probe(symbol, candles_arg, stride, snapshot=None, save_snapshot=None):
    from app.services.analysis_service import AnalysisService
    from market_data.candle_service import CandleService
    from strategy.strategy_engine import StrategyEngine

    if snapshot:
        candles = json.loads(Path(snapshot).read_text(encoding="utf-8"))
    else:
        candles = CandleService().load(symbol=symbol, resolution="1m")
        if candles:
            candles = candles[-candles_arg:]
            if save_snapshot:
                Path(save_snapshot).write_text(json.dumps(candles),
                                               encoding="utf-8")
    if not candles:
        print(f"no candles for {symbol} -- nothing measured")
        return 1

    analysis_service = AnalysisService()
    archives = diagnosis_context.load_archives(CandleService(), symbol)
    if not all(archives.values()):
        print(f"{symbol}: no 5m/15m archive -- MTF cannot be measured")
    else:
        print(f"{symbol}: higher time frames wired "
              f"(5m={len(archives['5m'])}, 15m={len(archives['15m'])})")

    def higher_for(end_time):
        return diagnosis_context.summaries(analysis_service, symbol,
                                           archives, end_time)

    engine = StrategyEngine(symbol)
    names = [s.name for s in engine.strategies]

    # One analyze pass; every sweep re-scores these stored analyses.
    stored = []
    atrs = []
    breakout_fires = 0
    fresh_blocks = 0
    block_mitigated = 0
    ticks = 0
    errors = 0
    started = time.perf_counter()
    for index in range(100, len(candles), stride):
        window = candles[max(0, index + 1 - 1500): index + 1]
        if len(window) < 100:
            continue
        higher = higher_for(int(window[-1].get("time") or 0))
        with contextlib.redirect_stdout(io.StringIO()):
            bundle = analysis_service.analyze(
                window, symbol=symbol, trade_mode="SWING", backtest=True,
                timeframe="1m", higher_timeframes=higher,
            )
        analysis = bundle.get("analysis")
        if not isinstance(analysis, dict):
            errors += 1
            continue
        stored.append(analysis)
        ticks += 1
        atr = ((analysis.get("indicators") or {}).get("atr14"))
        try:
            atrs.append(float(atr))
        except (TypeError, ValueError):
            pass
        if (analysis.get("breakout") or {}).get("valid"):
            breakout_fires += 1
        ob = analysis.get("order_block") or {}
        if ob.get("valid"):
            if ob.get("mitigated"):
                block_mitigated += 1
            else:
                fresh_blocks += 1
    elapsed = time.perf_counter() - started

    def score_all(strategies):
        """{(name, reason): count} of invalids + valid counts for a roster."""
        valid = collections.Counter()
        confidences = collections.defaultdict(list)
        reasons = collections.defaultdict(collections.Counter)
        for analysis in stored:
            for strategy in strategies:
                try:
                    result = strategy.evaluate(analysis)
                except Exception:  # noqa: BLE001 - a crash is a data point
                    reasons[strategy.name][_collapse("<crashed>") ] += 1
                    continue
                if result.get("valid"):
                    valid[strategy.name] += 1
                    try:
                        confidences[strategy.name].append(
                            float(result.get("confidence")))
                    except (TypeError, ValueError):
                        pass
                else:
                    reasons[strategy.name][_collapse(result.get("reason"))] += 1
        return valid, confidences, reasons

    print()
    print("=" * 74)
    print(f"ENTRY-SUPPLY PROBE -- {symbol} SWING")
    print(f"{len(candles)} candles, stride {stride}, {ticks} ticks, "
          f"{elapsed:.1f}s")
    print("=" * 74)

    stats = _percentiles(atrs)
    if stats:
        below = lambda t: sum(1 for a in atrs if a < t)  # noqa: E731
        print("\nTAPE -- ATR(14) distribution vs the shipped floors")
        print(f"  n={stats['n']}  min={stats['min']:.5f} "
              f"p10={stats['p10']:.5f} p50={stats['p50']:.5f} "
              f"p90={stats['p90']:.5f} max={stats['max']:.5f}")
        print(f"  ticks with ATR < 0.0015 (Momentum floor): "
              f"{below(0.0015)} {_share(below(0.0015), len(atrs))}")
        print(f"  ticks with ATR < 0.0008 (Breakout floor):  "
              f"{below(0.0008)} {_share(below(0.0008), len(atrs))}")
    print("\nTAPE -- upstream supply for the two detector-fed strategies")
    print(f"  breakout detector fired:      {breakout_fires} "
          f"{_share(breakout_fires, ticks)}")
    print(f"  fresh (unmitigated) blocks:   {fresh_blocks} "
          f"{_share(fresh_blocks, ticks)}")
    print(f"  valid-but-mitigated blocks:   {block_mitigated} "
          f"{_share(block_mitigated, ticks)}")

    valid, confidences, reasons = score_all(engine.strategies)
    print(f"\nPRODUCTION ROSTER ({len(names)} strategies: {', '.join(names)})")
    for name in names:
        n_valid = valid.get(name, 0)
        print(f"\n  {name}: {n_valid} valid "
              f"{_share(n_valid, ticks)} of ticks")
        if confidences.get(name):
            cstats = _percentiles(confidences[name])
            print(f"    confidence: min={cstats['min']:.0f} "
                  f"p50={cstats['p50']:.0f} max={cstats['max']:.0f}")
        for reason, n in reasons.get(name, collections.Counter()).most_common(5):
            print(f"    {n:6d} {_share(n, ticks)}  {reason}")

    # --- Counterfactuals: ONE threshold relaxed at a time, in-process ---
    sweeps = []
    for name, cls, attr, values in (
        ("XRP Momentum", None, "MIN_ATR", (0.0015, 0.0010, 0.0008, 0.0005)),
        ("XRP Breakout", None, "MIN_ATR", (0.0008, 0.0005, 0.0003, 0.0001)),
    ):
        strategy = next((s for s in engine.strategies if s.name == name), None)
        if strategy is None:
            continue
        cls = type(strategy)
        shipped = getattr(cls, attr, None)
        if shipped is None:
            continue
        print(f"\nCOUNTERFACTUAL -- {name}.{attr} (shipped {shipped})")
        for value in values:
            setattr(cls, attr, value)
            try:
                per_tick_valid = 0
                for analysis in stored:
                    try:
                        if strategy.evaluate(analysis).get("valid"):
                            per_tick_valid += 1
                    except Exception:  # noqa: BLE001
                        pass
            finally:
                setattr(cls, attr, shipped)
            label = "shipped" if value == shipped else ""
            print(f"  {attr}={value:.4f} -> {per_tick_valid:4d} valid "
                  f"signals {_share(per_tick_valid, ticks)} {label}")
            sweeps.append((name, attr, value, per_tick_valid))

    ob_strategy = next((s for s in engine.strategies
                        if s.name == "XRP Order Block"), None)
    if ob_strategy is not None:
        cls = type(ob_strategy)
        shared = cls.__mro__[1] if len(cls.__mro__) > 1 else cls
        for owner in (cls, shared):
            shipped = getattr(owner, "MIN_CONFIDENCE", None)
            if shipped is None:
                continue
            print(f"\nCOUNTERFACTUAL -- {cls.__name__}.MIN_CONFIDENCE "
                  f"(from {owner.__name__}, shipped {shipped})")
            for value in (shipped, 65, 60, 55):
                setattr(owner, "MIN_CONFIDENCE", value)
                try:
                    per_tick_valid = 0
                    for analysis in stored:
                        try:
                            if ob_strategy.evaluate(analysis).get("valid"):
                                per_tick_valid += 1
                        except Exception:  # noqa: BLE001
                            pass
                finally:
                    setattr(owner, "MIN_CONFIDENCE", shipped)
                print(f"  MIN_CONFIDENCE={value} -> {per_tick_valid:4d} "
                      f"valid signals {_share(per_tick_valid, ticks)} "
                      f"{'shipped' if value == shipped else ''}")
                sweeps.append((cls.__name__, "MIN_CONFIDENCE", value,
                               per_tick_valid))
            break

    print("\n" + "=" * 74)
    print("READ THIS BEFORE PROPOSING A CHANGE")
    print("=" * 74)
    print("  A counterfactual signal count is SUPPLY, not edge. Any change")
    print("  surfaced here still owes: regenerated cell export, walk-forward")
    print("  OOS folds, the M1 bar (P(exp<=0) <= 0.20, n >= 30) and the")
    print("  25% fee-share ceiling, in that order, before shipped config")
    print("  moves. Bars are never lowered (standing rule).")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="XRPUSD")
    parser.add_argument("--candles", type=int, default=10000)
    parser.add_argument("--stride", type=int, default=4)
    parser.add_argument("--snapshot", help="read the frozen candle slice")
    parser.add_argument("--save-snapshot", help="write the loaded slice here")
    args = parser.parse_args(argv)
    status = 0
    for raw in args.symbols.split(","):
        if not raw.strip():
            continue
        status = status or probe(normalize_symbol(raw.strip()),
                                 args.candles, args.stride,
                                 snapshot=args.snapshot,
                                 save_snapshot=args.save_snapshot)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
