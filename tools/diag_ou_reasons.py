"""Why does an OU Kalman book reject every bar?

The gate reported 0 trades for XRP at 100x, which is not a losing book -- it
is a book that never fires. `evaluate()` returns a reason string on every
rejection, so this tool counts them over a window and prints the distribution
of the quantity that actually decides the trade: the filter's predicted
reversion as a multiple of the fee floor.

    python -X utf8 -m tools.diag_ou_reasons --symbol XRPUSD --days 90
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORKSPACE))

WARMUP = 200


def _pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(q * (len(ordered) - 1)))
    return ordered[idx]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="XRPUSD")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--resolution", default="1m")
    parser.add_argument("--strategy", default="")
    args = parser.parse_args()

    from market_data.candle_service import CandleService
    from strategy.discovery import discovered_classes
    from strategy.math_kernel import atr, closes, fee_floor, kalman_zscore

    symbol = args.symbol.upper()
    from strategy.registry import base_strategy_name

    classes = discovered_classes(symbol)
    if args.strategy:
        wanted = base_strategy_name(args.strategy)
        match = [c for c in classes if base_strategy_name(c.name) == wanted]
    else:
        match = [c for c in classes if "ou kalman" in c.name.lower()]
    if not match:
        print("no matching class for", symbol, args.strategy, "->", [c.name for c in classes])
        return 2
    strategy = match[0]()

    candles = CandleService().load(symbol=symbol, resolution=args.resolution)
    cutoff = candles[-1]["time"] - args.days * 86400
    window = [c for c in candles if c["time"] >= cutoff]
    print(
        f"[diag] {symbol} {strategy.name} {args.days}d {args.resolution} "
        f"candles={len(window)} Z_ENTRY={getattr(strategy, 'Z_ENTRY', 2.0)} "
        f"fee_mult={getattr(strategy, 'FEE_MULT', 8.0)} "
        f"model_only={getattr(strategy, 'MODEL_TARGET_ONLY', False)}",
        flush=True,
    )

    reasons = Counter()
    ratios = []
    floor_ratio = getattr(strategy, "FEE_MULT", 8.0)
    z_entry = getattr(strategy, "Z_ENTRY", 2.0)
    max_hl = getattr(strategy, "MAX_HALF_LIFE", 30)

    from strategy.btc.ou_kalman import BTCOUKalman

    obs = getattr(strategy, "OBSERVATION_FRAC", BTCOUKalman.OBSERVATION_FRAC)
    proc = getattr(strategy, "PROCESS_FRAC", BTCOUKalman.PROCESS_FRAC)

    step = 1
    for i in range(WARMUP, len(window), step):
        bar = window[i]
        price = float(bar.get("close") or 0.0)
        if price <= 0:
            continue
        slice_ = window[max(0, i - WARMUP + 1) : i + 1]
        values = closes(slice_, WARMUP)
        if len(values) < 80:
            continue
        z, fair = kalman_zscore(values, obs, proc)
        if z is None or fair is None:
            reasons["no kalman state"] += 1
            continue
        if abs(z) < z_entry:
            reasons["|z| below threshold"] += 1
            continue
        reasons["|z| qualified"] += 1
        model_distance = abs(fair - price)
        floor_distance = fee_floor(price, floor_ratio)
        # Both quantities are absolute prices; the ratio is what decides it.
        ratios.append(model_distance / floor_distance if floor_distance else 0.0)

    print("[diag] rejection counts:")
    for reason, count in reasons.most_common():
        print(f"    {count:7d}  {reason}")

    if ratios:
        print("[diag] predicted reversion / fee floor, on |z|-qualified bars:")
        print(f"    bars                 {len(ratios)}")
        for q, label in ((0.5, "median"), (0.75, "p75"), (0.9, "p90"), (0.99, "p99")):
            value = _pct(ratios, q)
            print(f"    {label:<8}              {value:.2f}x")
        for mult in (1.0, 2.0, 4.0, 6.0, 8.0):
            share = sum(1 for r in ratios if r >= mult) / len(ratios) * 100
            print(f"    clears {mult:>4.1f}x floor     {share:5.1f}% of bars")
        print(
            f"    bars needing {max_hl} bars of half-life or less is the "
            f"second gate; it can only shrink these counts"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
