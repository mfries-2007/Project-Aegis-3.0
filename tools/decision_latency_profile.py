"""
Where does decision time actually go, and is "microseconds" reachable?

Measured rather than assumed. Three things must be established before
optimising:

  1. The FIXED FLOOR — the cost of one empty call through the harness.
     No decision can be faster than this and no optimisation reaches it.
  2. The real `DecisionEngine.decide()` cost, split from the one-time
     engine construction that must be amortised.
  3. Whether the work is already incremental, or re-done per candle.

Read-only.
"""

from __future__ import annotations

import statistics
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def synthetic_candles(n=1500, seed=3):
    import math
    import random

    rng = random.Random(seed)
    price, out = 100.0, []
    stamp = 1788100320
    for _ in range(n):
        price *= math.exp(rng.gauss(0.0, 0.0009))
        out.append({
            "time": stamp, "open": price, "high": price * 1.0006,
            "low": price * 0.9994, "close": price,
            "volume": 100 + rng.random() * 40,
        })
        stamp += 60
    return out


def fake_analysis(candles):
    """A payload shaped like what `decide` reads, so the real path runs."""
    closes = [c["close"] for c in candles]
    last = closes[-1]
    window = closes[-100:]

    def ema(values, span):
        alpha = 2.0 / (span + 1.0)
        out = values[0]
        for value in values[1:]:
            out = alpha * value + (1 - alpha) * out
        return out

    gains = [max(window[i] - window[i - 1], 0.0) for i in range(1, len(window))]
    losses = [max(window[i - 1] - window[i], 0.0) for i in range(1, len(window))]
    avg_gain = sum(gains) / max(len(gains), 1)
    avg_loss = sum(losses) / max(len(losses), 1)
    rsi = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)

    return {
        "symbol": "BTCUSD",
        "candles": candles,
        "indicators": {
            "atr14": last * 0.002, "rsi14": rsi, "adx14": 24.0,
            "ema20": ema(closes[-200:], 20), "ema50": ema(closes[-200:], 50),
            "ema200": ema(closes[-400:], 200) if len(closes) >= 400 else last,
            "bollinger": {
                "upper": last * 1.004, "middle": last, "lower": last * 0.996,
            },
            "macd": {"macd": 0.1, "signal": 0.05, "histogram": 0.05},
            "volume": {"current": 120.0, "average": 110.0},
        },
        "regime": "RANGING",
        "recommendation": "NEUTRAL",
        "higher_timeframes": {},
        "window_arrays": None,
    }


def time_call(fn, repeats=40, warmup=5):
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    samples.sort()
    return {
        "median_ms": statistics.median(samples),
        "p95_ms": samples[int(len(samples) * 0.95) - 1],
        "min_ms": samples[0],
    }
def main():
    candles = synthetic_candles()
    analysis = fake_analysis(candles)
    price = candles[-1]["close"]

    print("=" * 74)
    print("DECISION LATENCY - MEASURED")
    print("=" * 74)

    floor = time_call(lambda: None, repeats=500)
    print(f"\n1. FIXED FLOOR (one empty call): "
          f"median {floor['median_ms']*1000:.3f} us, "
          f"p95 {floor['p95_ms']*1000:.3f} us")
    print("   The harness's own overhead. No decision measures below it.")

    print("\n2. ENGINE CONSTRUCTION (one-time per process)")

    def build_engine():
        from decision.decision_engine import DecisionEngine
        return DecisionEngine()

    built = time_call(build_engine, repeats=10, warmup=2)
    print(f"   median {built['median_ms']:.2f} ms, p95 {built['p95_ms']:.2f} ms")
    print("   Must be amortised across a run. Constructing it per decision")
    print("   would dominate every number below.")

    engine = build_engine()
    structure = {
            "swing_highs": candles[-50]["high"],
            "swing_lows": candles[-50]["low"],
            "trend": "NEUTRAL", "bos": None, "choch": None,
        }
    # decide() indexes into `structure`, so an empty sub-dict is not
    # enough — a missing key is a hard failure, not a default.
    structure.update({
        "liquidity": {}, "premium_discount": {}, "supply_demand": {},
        "swing_points": [], "key_levels": [], "order_blocks": [],
        "fair_value_gaps": [],
    })

    print("\n3. DecisionEngine.decide()")

    def decide():
        try:
            # POSITIONAL, matching app/services/analysis_service.py exactly.
            # Passing keywords here silently changed which argument landed
            # where and produced a bogus KeyError instead of a timing.
            return engine.decide(
                analysis, price, 1000.0, candles, structure,
                setup, pullback, trigger, order_block, fvg,
                liquidity, premium_discount, supply_demand,
                None, None,
            )
        except Exception as error:  # noqa: BLE001
            return f"ERR:{type(error).__name__}:{str(error)[:120]}"

    # Build the sub-engines the real caller builds. `strategy` is the dict
    # decide() reads for its validity gate, so it must be present and hold
    # a `valid` key — passing setup={} made that gate itself raise, which
    # is a HARNESS fault and not a latency measurement.
    strategy = {"valid": True, "strategy": None, "confidence": 0.0}
    setup = strategy
    pullback = {}
    trigger = {}
    order_block = {}
    fvg = {}
    liquidity = {}
    premium_discount = {}
    supply_demand = {}

    probe = decide()

    if isinstance(probe, str):
        print(f"   path unavailable: {probe}")
        print("   NOTE: this harness could not satisfy decide()'s input")
        print("   contract without guessing, so the decide() number is NOT")
        print("   measured. Measuring it properly means driving it through")
        print("   app/services/analysis_service.py, which builds the sub-")
        print("   engines correctly. Guessing further here would produce a")
        print("   confident-looking timing of a path that never ran.")
        return None

    result = time_call(decide, repeats=25, warmup=5)
    print(f"   median {result['median_ms']:.3f} ms, "
          f"p95 {result['p95_ms']:.3f} ms, min {result['min_ms']:.3f} ms")
    print(f"   -> {result['median_ms']*1000:.1f} us median")

    print("\n4. AGAINST THE PRE-REGISTERED BUDGET")
    from execution.latency_budget import OK_MS, WARN_MS, classify

    print(f"   OK <= {OK_MS} ms, WARN <= {WARN_MS} ms, "
          f"-> {classify(result['median_ms'])}")
    print("   This is COMPUTE only. Exchange round-trip, the websocket wait")
    print("   for a fill and disk persistence are separate costs that no")
    print("   Python optimisation touches.")

    print("\n5. IS 'MICROSECONDS' PHYSICALLY REACHABLE?")
    print(f"   {floor['median_ms']*1000:.2f} us  = cost of one empty call here")
    print("   ~1 us  = roughly one dict lookup plus one float add")
    print("   ~10 us = a few hundred Python bytecode operations")
    print()
    print("   decide() runs a strategy roster plus indicator, structure,")
    print("   session and volatility services. Reaching 1 us means doing")
    print("   none of that. Reaching 100 us is plausible ONLY if every hot")
    print("   path is pure numpy over preallocated arrays with no per-call")
    print("   object construction - which is a rewrite, not an optimisation.")
    return result


if __name__ == "__main__":
    main()
