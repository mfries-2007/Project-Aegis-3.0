"""Sweep target size and fee clearance, using the lock-free probe.

The 2026-11-09 round showed the family's problem was geometric, not
directional: targets were 1.5-3 ATR while the round trip costs 0.118% of
notional, so fee/gross ran 47%-4,387% and almost nothing could win. This
tool searches the two parameters that control that ratio directly:

    TP multiple   reward distance in ATR (or range) units
    FEE_MULT      minimum target = FEE_MULT x round-trip fee

Everything else — the model, the entry trigger, the fee schedule, the lot
rounding — is held fixed, so a win here is attributable to geometry.

It uses tools.signal_probe's simulator, which is fast and takes no engine
lock. Results are triage: the engine gate still decides.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]


def _tp_attr(strategy):
    for name in ("TP_ATR", "TP_K", "TP_MULT"):
        if hasattr(strategy, name):
            return name
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--leverage", type=float, default=100.0)
    parser.add_argument("--balance", type=float, default=5.0)
    parser.add_argument("--risk", type=float, default=0.05)
    parser.add_argument("--tps", default="4,6,10")
    parser.add_argument("--fee-mults", default="6,10,15")
    args = parser.parse_args()

    sys.path.insert(0, str(WORKSPACE))

    from config.instruments import fee_rate, lot_size
    from market_data.candle_service import CandleService
    from tools.signal_probe import WARMUP, _metrics, _run_one, _strategies

    tps = [float(x) for x in args.tps.split(",") if x.strip()]
    fee_mults = [float(x) for x in args.fee_mults.split(",") if x.strip()]

    service = CandleService()
    cache = {}
    results = []

    for symbol, base in _strategies():
        if symbol not in cache:
            raw = service.load(symbol=symbol, resolution="1m")
            cutoff = raw[-1]["time"] - args.days * 86400
            cache[symbol] = [r for r in raw if r["time"] >= cutoff]
        rows = cache[symbol]
        if len(rows) < WARMUP + 100:
            continue

        attr = _tp_attr(base)
        if attr is None:
            print(f"[sweep] {base.name}: no TP attribute, skipped", flush=True)
            continue

        for tp in tps:
            for fee_mult in fee_mults:
                strategy = type(base)()
                setattr(strategy, attr, float(tp))
                setattr(strategy, "FEE_MULT", float(fee_mult))

                trades, small = _run_one(
                    symbol,
                    strategy,
                    rows,
                    balance=args.balance,
                    leverage=args.leverage,
                    risk_pct=args.risk,
                    fee_rate=fee_rate(symbol, "taker") * 2,
                    lot=lot_size(symbol),
                )
                days = (rows[-1]["time"] - rows[WARMUP]["time"]) / 86400
                metrics = _metrics(trades, days)
                metrics.update(
                    {
                        "symbol": symbol,
                        "strategy": base.name,
                        "tp": tp,
                        "fee_mult": fee_mult,
                        "skipped_small": small,
                    }
                )
                results.append(metrics)
                print(
                    f"{symbol:7} {base.name:22} tp={tp:<5g} fee={fee_mult:<5g} "
                    f"trades={metrics['trades']:5} "
                    f"({metrics['trades_per_day']:6.2f}/d) "
                    f"WR={metrics['win_rate']:5.1f}% "
                    f"net={metrics['net']:9.3f} PF={metrics['profit_factor']}",
                    flush=True,
                )

    results.sort(key=lambda row: row["net"], reverse=True)
    out = WORKSPACE / "data" / "backtests" / "gate" / (
        f"sweep_{args.leverage:g}x.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")

    print("\n[sweep] TOP 10 BY NET:")
    for row in results[:10]:
        print(
            f"  {row['symbol']:7} {row['strategy']:22} tp={row['tp']:<5g} "
            f"fee={row['fee_mult']:<5g} net={row['net']:+9.3f} "
            f"trades={row['trades']:5} ({row['trades_per_day']:.2f}/d)"
        )
    positives = [r for r in results if r["net"] > 0]
    print(f"[sweep] configs={len(results)}  positive={len(positives)}  saved={out}")


if __name__ == "__main__":
    main()
