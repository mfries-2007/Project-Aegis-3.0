"""A/B harness for the vectorization pass: run a backtest slice and
snapshot the per-candle decision stream + completed trades, so the
optimized pipeline can be verified decision-identical against the
baseline.

Usage: python -m tools.bench_backtest_slice --candles 3000 --symbol BTCUSD --mode SWING
Prints: elapsed, ms/candle, projected 86k/150k-candle times, and the
SHA256 of the decision signature (per candle: valid/side/entry/sl/tp/
confidence/strategy + completed-trade stream).
"""

import argparse
import hashlib
import json
import time


def _sig_decision(d):
    return (
        d.get("valid"),
        d.get("side"),
        d.get("entry"),
        d.get("stop_loss"),
        d.get("take_profit"),
        d.get("confidence"),
        d.get("strategy"),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candles", type=int, default=3000)
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SWING")
    args = parser.parse_args()

    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_runner import BacktestRunner
    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print("no candles")
        return 1
    candles = candles[-args.candles :]
    print(
        f"Bench {args.symbol} {args.mode} on {len(candles)} candles..."
    )

    analysis = AnalysisService()
    runner = BacktestRunner(analysis)

    started = time.perf_counter()
    result = runner.engine.run(
        candles=candles,
        balance=50,
        symbol=args.symbol,
        trade_mode=args.mode,
    )
    elapsed = time.perf_counter() - started

    per_candle_ms = elapsed / len(candles) * 1000
    print(
        f"Elapsed: {elapsed:.1f}s | {per_candle_ms:.2f} ms/candle | "
        f"86k: {per_candle_ms * 86000 / 60000:.0f} min | "
        f"150k: {per_candle_ms * 150000 / 60000:.0f} min"
    )

    decisions = result.get("decisions", [])
    trades = result.get("completed_trades", [])

    # Fingerprint the INPUT window too: the live app appends candles
    # between runs, which slides the slice and shifts every signature.
    # Printing this separates "data moved" from "code is nondeterministic".
    data_fp = hashlib.sha256(
        json.dumps(
            [c["time"] for c in (candles[0], candles[-1])], default=str
        ).encode()
    ).hexdigest()[:12]
    print(
        f"input window: {candles[0]['time']} -> {candles[-1]['time']} (fp {data_fp})"
    )

    h = hashlib.sha256()
    for row in decisions:
        d = row.get("decision") or {}
        h.update(
            json.dumps(
                _sig_decision(d), sort_keys=True, default=str
            ).encode()
        )
    trade_sig = [
        (
            t.get("entry_time"),
            t.get("side"),
            t.get("entry_price"),
            t.get("exit_price"),
            t.get("pnl"),
        )
        for t in trades
    ]
    h.update(json.dumps(trade_sig, default=str).encode())

    print(f"decisions: {len(decisions)} | trades: {len(trades)}")
    print(f"final_balance: {result.get('final_balance', result.get('balance'))}")
    print(f"signature: {h.hexdigest()[:16]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
