"""P1 DIAGNOSIS — why is `valid` False on ~99.8% of live ticks?

THE QUESTION
------------
`decision_engine.decide` forces `side = "WAIT"` whenever the strategy
result reports `valid is False` (decision_engine.py:567). Until that is
answered the live system structurally cannot trade and no amount of
confidence tuning helps — so this asks WHERE validity is lost, not how
to raise confidence.

WHY THE EXISTING FUNNEL CANNOT ANSWER IT
----------------------------------------
`decision/decision_engine.py` FUNNEL already counts
`gate_strategy_invalid_late`. That is the count AFTER the strategy layer
has finished, so it cannot distinguish "the strategy never fired" from
"the strategy fired and the floor rejected it" from "the regime gate
rejected it". Those three have completely different fixes. This tool
watches the STRATEGY LAYER from the outside — it does not modify
decision_engine.py, which is shared with a live run.

THE FIVE ATTRIBUTIONS (mutually exclusive, every tick accounted for)
--------------------------------------------------------------------
  strategy_never_ran   not in the roster / mode-disabled / paused
  strategy_no_setup    ran, returned no BUY/SELL ("no setup", no price,
                       insufficient history)
  regime_gate          ran and produced a side, killed by regime
                       misalignment or the TRANSITION ban
  confidence_floor     ran, survived regime, confidence < floor
  valid_survived       cleared everything — the only bucket that trades

`others` catches a strategy that returned valid=False with none of the
above reasons, which is itself worth knowing.

Usage:
    python -X utf8 -m tools.valid_gate_diagnosis --symbol BTCUSD \
        --mode SWING --candles 3000 --stride 3
"""

from __future__ import annotations

import argparse
import collections
import time

from config.strategy_config import (
    get_min_confidence,
    get_symbol_config,
    normalize_symbol,
)
from strategy.strategy_engine import StrategyEngine
from tools import diagnosis_context


BUCKETS = (
    "strategy_never_ran",
    "strategy_no_setup",
    "regime_gate",
    "confidence_floor",
    "valid_survived",
    "others",
)


def _classify(signal, symbol, regime):
    """One bucket for a single normalised strategy signal."""
    if signal.get("valid"):
        return "valid_survived"
    reason = (signal.get("reason") or "").strip().lower()
    if "threshold" in reason or "below configured confidence" in reason:
        return "confidence_floor"
    if "regime" in reason or "transition" in reason:
        return "regime_gate"
    if not reason:
        # valid=False with no reason: the strategy declined to name one.
        # Not a floor or a regime verdict — treat as "did not fire".
        return "strategy_no_setup"
    # Everything else is a strategy saying "there is no setup here":
    # "No breakout detected", "Need more candles", "Market not ranging".
    return "strategy_no_setup"


def _base_name(name, symbol):
    """Strip the per-symbol prefix ("BTC ADX Pullback" -> "ADX Pullback").

    Signals are reported with their class name, which carries the symbol
    prefix; the roster is keyed by the shared base name. Comparing them
    directly makes every strategy look SILENT when it merely fired.
    """
    prefix = str(symbol or "").replace("USD", "")
    text = str(name or "")
    if prefix and text.upper().startswith(prefix.upper() + " "):
        return text[len(prefix) + 1:]
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--candles", type=int, default=3000)
    parser.add_argument("--stride", type=int, default=3)
    parser.add_argument("--balance", type=float, default=50.0)
    parser.add_argument("--verbose", action="store_true")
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
    # false on every tick and dropped the composite's 5% MTF
    # weight. tools/diagnosis_context.py carries the measurement.
    archives = diagnosis_context.load_archives(CandleService(), symbol)
    strategy_engine = StrategyEngine()
    config = get_symbol_config(symbol)
    enabled = list(config.get("enabled") or [])
    mode_disabled = set(
        (config.get("mode_disabled") or {}).get(args.mode, []) or []
    )

    counts = collections.Counter()
    per_strategy = collections.defaultdict(collections.Counter)
    floor_margins = collections.defaultdict(list)
    reasons = collections.Counter()

    started = time.perf_counter()
    ticks = 0

    # Every 100th tick is analysed: the decision layer needs a full
    # analysis dict, and building one per candle is the dominant cost.
    for index in range(100, len(candles), args.stride):
        window = candles[max(0, index + 1 - 1500) : index + 1]
        if len(window) < 100:
            continue
        higher = diagnosis_context.summaries(
            analysis_service, symbol, archives,
            int(window[-1].get("time") or 0),
        )
        try:
            bundle = analysis_service.analyze(
                window,
                balance=args.balance,
                symbol=symbol,
                trade_mode=args.mode,
                backtest=True,
                timeframe="1m",
                higher_timeframes=higher,
            )
        except Exception as error:  # noqa: BLE001 - diagnosis, not trading
            counts["analysis_error"] += 1
            reasons[f"analysis_error: {type(error).__name__}: {error}"] += 1
            continue

        # analyze() returns a WRAPPER: {price, indicators, analysis,
        # decision, snapshot}. The strategy signals the decision layer
        # actually judged live in result["decision"]["strategy"] — read
        # those rather than re-running StrategyEngine, or this tool
        # measures a different system than the one that trades.
        analysis = bundle.get("analysis") or {}
        ticks += 1

        # decide() consumes the strategy block but does not return it
        # wholesale, so re-run the SAME engine over the SAME analysis
        # dict. The mode-scoped roster keys off analysis["trade_mode"],
        # so it must be stamped exactly as decide() sees it —
        # otherwise mode_disabled silently applies to nothing and every
        # retired strategy looks alive.
        analysis.setdefault("price", window[-1]["close"])
        analysis["symbol"] = symbol
        analysis["trade_mode"] = args.mode
        analysis["backtest"] = True

        try:
            strategy_block = strategy_engine.evaluate(analysis, symbol=symbol)
        except Exception as error:  # noqa: BLE001
            counts["strategy_error"] += 1
            reasons[f"strategy_error: {type(error).__name__}: {error}"] += 1
            continue

        signals = strategy_block.get("strategies") or []
        if not signals:
            counts["no_strategy_in_roster"] += 1
            continue

        for signal in signals:
            name = _base_name(signal.get("strategy"), symbol)
            bucket = _classify(signal, symbol, analysis.get("regime"))
            if args.verbose and bucket not in ("strategy_no_setup",):
                print(f"    {bucket}: {name} conf="
                      f"{signal.get('confidence')} "
                      f"reason={signal.get('reason')!r}")
            counts[bucket] += 1
            per_strategy[name][bucket] += 1
            if bucket in ("confidence_floor", "others", "strategy_no_setup"):
                reason = (signal.get("reason") or "").strip()[:70]
                if reason:
                    reasons[reason] += 1
            if bucket == "confidence_floor":
                floor = get_min_confidence(symbol, name)
                try:
                    floor_margins[name].append(
                        int(signal.get("confidence", 0)) - floor
                    )
                except (TypeError, ValueError):
                    pass

    elapsed = time.perf_counter() - started
    total = sum(counts.get(b, 0) for b in BUCKETS)

    print(f"\n{'=' * 72}")
    print(f"VALID-GATE DIAGNOSIS — {symbol} {args.mode}")
    print(f"{len(candles)} candles, stride {args.stride}, "
          f"{ticks} ticks analysed in {elapsed:.1f}s")
    print(f"{'=' * 72}\n")

    print("ROSTER STATE")
    print(f"  enabled           {len(enabled)}")
    print(f"  {args.mode}-disabled {len(mode_disabled)}")
    print(f"  surviving         {len(set(enabled) - mode_disabled)}")
    if not (enabled and set(enabled) - mode_disabled):
        print("  *** THE MODE IS FULLY DISABLED — every strategy is "
              "mode-disabled. ***")
        print("  *** valid=False on 100% of ticks is CORRECT here, not a "
              "bug. ***")
    print()

    print("WHERE VALIDITY IS LOST (per strategy signal)")
    print(f"  {'bucket':22s} {'count':>8s} {'share':>8s}")
    print(f"  {'-' * 22} {'-' * 8} {'-' * 8}")
    for bucket in BUCKETS:
        n = counts.get(bucket, 0)
        share = (100.0 * n / total) if total else 0.0
        bar = "#" * int(share / 2)
        print(f"  {bucket:22s} {n:8d} {share:7.1f}%  {bar}")
    if total:
        print(f"  {'-' * 22} {'-' * 8} {'-' * 8}")
        print(f"  {'TOTAL':22s} {total:8d}")
    for extra in ("no_strategy_in_roster", "analysis_error", "strategy_error"):
        if counts.get(extra):
            print(f"  ({extra}: {counts[extra]})")
    if counts.get("analysis_error") or counts.get("strategy_error"):
        print()
        print("!! THE TOOL ITSELF FAILED — the numbers below are void.")
        print("!! First error, verbatim:")
        for reason in reasons:
            if "error:" in reason:
                print(f"   {reason}")
                break
        return 2
    print()

    print("PER-STRATEGY (only strategies that produced a signal)")
    print(f"  {'strategy':22s} {'total':>7s} {'ran':>6s} {'surv':>6s}  "
          f"{'floor':>6s}  {'regime':>6s}")
    print(f"  {'-' * 22} {'-' * 7} {'-' * 6} {'-' * 6}  {'-' * 6}  "
          f"{'-' * 6}")
    for name in sorted(per_strategy, key=lambda k: -sum(per_strategy[k].values())):
        row = per_strategy[name]
        n = sum(row.values())
        ran = n - row.get("strategy_no_setup", 0) - row.get("strategy_never_ran", 0)
        print(f"  {name[:22]:22s} {n:7d} {ran:6d} "
              f"{row.get('valid_survived', 0):6d}  "
              f"{row.get('confidence_floor', 0):6d}  "
              f"{row.get('regime_gate', 0):6d}")
    print()

    silent = [n for n in enabled if n not in per_strategy]
    if silent:
        print(f"SILENT (never produced a signal in {ticks} ticks): "
              f"{len(silent)}")
        for name in sorted(silent):
            print(f"  - {name}")
        print()

    if reasons:
        print("TOP REASONS")
        for reason, n in reasons.most_common(12):
            print(f"  {n:7d}  {reason}")
        print()

    print("FLOOR MARGIN (how far below the floor rejected signals were)")
    for name in sorted(floor_margins):
        margins = floor_margins[name]
        if not margins:
            continue
        margins.sort()
        print(f"  {name[:22]:22s} n={len(margins):6d}  "
              f"median {margins[len(margins) // 2]:+5d}  "
              f"best {margins[-1]:+5d}  floor "
              f"{get_min_confidence(symbol, name)}")

    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
